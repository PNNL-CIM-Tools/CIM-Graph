"""Per-object serialization of CIM objects to RDF/XML, JSON-LD, and SPARQL triples.

Which attributes are written, and how each value is classified, comes from the
field metadata via :func:`cimgraph.core.attribute_utils.iter_properties`. This
module only renders those properties in each output format.
"""
from __future__ import annotations

import logging
import re
import sys
from typing import Iterable
from xml.sax.saxutils import escape

from cimprofiles.identity import as_uuid, normalize_identifier
from cimprofiles.jsonld.build import HEADER_TERMS
from cimprofiles.merge import merge_namespaces

from cimgraph.core.attribute_utils import (BARE_TERM_PREFIXES, Property, get_attr_declaring_class,
                                           get_serialized_attributes, iter_properties)
from cimgraph.core.env_vars import get_iec61970_552, get_namespace, get_url
from cimgraph.core.validation import is_external_iri, validate_iri_text

_log = logging.getLogger(__name__)

RDF_NAMESPACE = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'
MD_NAMESPACE = 'http://iec.ch/TC57/61970-552/ModelDescription/1#'
XSD_NAMESPACE = 'http://www.w3.org/2001/XMLSchema#'

# The file format's own namespaces. CIM and extension prefixes come from the profile
# (profile_namespaces).
SERIALIZATION_NAMESPACES = {'md': MD_NAMESPACE, 'rdf': RDF_NAMESPACE}

# The naming of IdentifiedObject every part of a merged profile writes for the objects it writes,
# though some parts' IdentifiedObject declares none (cim18v17's asset, protection and nc_schedule)
NAMING_ATTRIBUTES = frozenset({'mRID', 'name', 'description'})

RDF_XML_CLOSE = '</rdf:RDF>\n'


def profile_namespaces(classes: Iterable[type]) -> dict[str, str]:
    """
    Return the {prefix: namespace URI} map for serializing objects of these CIM classes:
    the NAMESPACES declared by each profile module that defines one (cimantic-graphs.xsl
    output; a merged profile's classes live in the merged module), then
    SERIALIZATION_NAMESPACES. A graph dict passes as its classes. Bare-term vocabularies get
    their usual prefixes (dct:, not a profile's dcterms:), which the JSON-LD contexts type
    their terms with (dct:issued is an xsd:dateTime).
    """
    modules = sorted({sys.modules[cls.__module__] for cls in classes}, key=lambda module: module.__name__)
    for module in modules:
        if not hasattr(module, 'NAMESPACES'):
            raise ValueError(f'Profile module {module.__name__} declares no NAMESPACES; '
                             f'regenerate the profile (or its parts) with the cimantic-graphs CIMTool builder')
    namespaces = merge_namespaces(*(module.NAMESPACES for module in modules), SERIALIZATION_NAMESPACES)
    return {BARE_TERM_PREFIXES.get(uri, prefix): uri for prefix, uri in namespaces.items()}


def _prefix(namespaces: dict, namespace: str) -> str:
    """Return the prefix for a namespace URI, failing clearly if it is not mapped."""
    for prefix, uri in namespaces.items():
        if uri == namespace:
            return prefix
    raise KeyError(f'Namespace {namespace} has no prefix in the profile NAMESPACES')


def _literal_datatype(prop: Property) -> str | None:
    """The XSD datatype IRI of a bare term's literal, as the JSON-LD contexts type it
    (HEADER_TERMS: dct:issued is an xsd:dateTime), so RDF/XML and SPARQL state the same
    triple. None for other literals, which are plain."""
    prefix = BARE_TERM_PREFIXES.get(prop.namespace)
    if prop.kind != 'literal' or prefix is None:
        return None
    coercion = HEADER_TERMS.get(f'{prefix}:{prop.name}', {}).get('@type', '')
    if not coercion.startswith('xsd:'):
        return None
    return XSD_NAMESPACE + coercion.removeprefix('xsd:')


def _literal_text(value) -> str:
    if isinstance(value, bool):
        return 'true' if value else 'false'
    return str(value)


def rdf_id_text(uuid_text: str, style: str | None = None) -> str:
    """
    Returns a UUID as written in rdf:ID, rdf:about, rdf:resource and RDF IRIs for a
    serialization style (default: CIMG_IEC61970_552). 552-NEW 'urn:uuid:' IRIs carry the
    bare UUID; 552-LEGACY and CGMES rdf:IDs start with '_' (an XML ID cannot start with a
    digit).
    """
    style = style or get_iec61970_552()
    return uuid_text if style == '552-NEW' else '_' + uuid_text


def rdf_identifier(obj, style: str | None = None) -> str:
    """Returns a CIM object's identifier as written in RDF for a style (see rdf_id_text)."""
    return rdf_id_text(obj.uri(), style)


def mrid_text(obj, mrid: str, style: str | None = None) -> str:
    """
    Returns IdentifiedObject.mRID as written for a style. An mRID that is the object's own
    UUID is '_<uuid>' in 552-LEGACY and '<uuid>' in CGMES and 552-NEW; any other mRID
    (e.g. 'LINE_650_632') is written as-is.
    """
    if as_uuid(mrid) != obj.identifier:
        return mrid
    style = style or get_iec61970_552()
    return '_' + obj.uri() if style == '552-LEGACY' else obj.uri()


def _reference_text(value, style: str | None = None) -> str:
    """
    A reference is a resolved CIM object or a string: a bare uri() or the raw text of an
    unresolved reference. UUIDs get the style's form once; other strings are kept as-is,
    and must be valid IRI text so they cannot break out of rdf:resource or a SPARQL IRI.
    """
    if not isinstance(value, str):
        return rdf_identifier(value, style)
    if as_uuid(value):
        return rdf_id_text(normalize_identifier(value), style)
    return validate_iri_text(value)


def _resource_iri(value, rdf_resource: str) -> str:
    """A reference as an rdf:resource or SPARQL IRI: an external IRI (a licence) as written,
    else rdf_resource and the object's or UUID's identifier in the 552 style's form."""
    if is_external_iri(value):
        return validate_iri_text(value)
    return rdf_resource + _reference_text(value)


def _profile_attributes(cim_class: type, profile) -> tuple[str, ...]:
    """
    The serialized attributes of cim_class that `profile` declares: those whose declaring class
    in cim_class's hierarchy is a class of the profile with that field (a location part's
    PowerSystemResource.Location for an ACLineSegment), and NAMING_ATTRIBUTES.
    """
    attributes = []
    for attribute in get_serialized_attributes(cim_class):
        profile_class = getattr(profile, get_attr_declaring_class(cim_class, attribute).__name__, None)
        if attribute in NAMING_ATTRIBUTES or attribute in getattr(profile_class, '__dataclass_fields__', {}):
            attributes.append(attribute)
    return tuple(attributes)


def _has_value(obj, attributes: tuple[str, ...]) -> bool:
    """Whether the object has a value for one of the attributes other than its naming."""
    for attribute in attributes:
        value = getattr(obj, attribute)
        if attribute not in NAMING_ATTRIBUTES and value is not None and value != []:
            return True
    return False


def profile_objects(graph: dict, profile) -> list[tuple[type, tuple[str, ...], list]]:
    """
    The objects of a graph ({cim_class: {identifier: obj}}) that `profile` writes, as
    [(cim_class, attributes, objects)], classes by name and objects by URI, so output is stable
    between runs. A part of the graph's merged profile (cim18v17.location) so writes only its own
    triples: the attributes it declares (see _profile_attributes), of the objects of the
    classes it lists (__all__) and of any other object that has a value for one of them other
    than its naming (an ACLineSegment with a Location). profile None writes every object with
    all its serialized attributes.
    """
    written = []
    for cim_class in sorted(graph, key=lambda cls: cls.__name__):
        objects = sorted(graph[cim_class].values(), key=lambda obj: obj.uri())
        if profile is None:
            attributes = get_serialized_attributes(cim_class)
        else:
            attributes = _profile_attributes(cim_class, profile)
            if cim_class.__name__ not in profile.__all__:
                objects = [obj for obj in objects if _has_value(obj, attributes)]
        if objects:
            written.append((cim_class, attributes, objects))
    return written


def _identifier_tag(obj, namespaces: dict, write_identifier: bool | None) -> str | None:
    """
    The property element of an object's identifier, or None to write none.

    write_identifier None follows the profile: a profile that declares the identifier in a
    namespace writes it, as dct:identifier in a bare-term vocabulary (md:Model and its
    children) or Identity.identifier in any other (CIM18's cim:Identity.identifier); one
    that does not (CIM16, CIM17, CGMES) writes none. True also writes cim:Identity.identifier
    where the profile declares none; False writes none.
    """
    if write_identifier is False:
        return None
    namespace = type(obj).__dataclass_fields__['identifier'].metadata.get('namespace')
    if namespace in BARE_TERM_PREFIXES:
        return f'{_prefix(namespaces, namespace)}:identifier'
    if namespace is not None:
        return f'{_prefix(namespaces, namespace)}:Identity.identifier'
    if write_identifier:
        return 'cim:Identity.identifier'
    return None


def _with_style_mrid(obj, prop: Property, style: str | None = None) -> Property:
    if prop.name == 'IdentifiedObject.mRID' and isinstance(prop.value, str):
        return prop._replace(value=mrid_text(obj, prop.value, style))
    return prop


def rdf_xml_identifiers() -> tuple[str, str]:
    """
    Return (about, resource) prefixes for the active IEC 61970-552 format:
    ``('rdf:about="urn:uuid:', 'urn:uuid:')`` or ``('rdf:ID="', '#')``.
    Identifiers follow them in their style's form (rdf_id_text).
    """
    if get_iec61970_552() == '552-NEW':
        return 'rdf:about="urn:uuid:', 'urn:uuid:'
    return 'rdf:ID="', '#'


# The prefix of an element name. Text and attribute values are escaped, so '<' starts only tags.
_ELEMENT_PREFIX = re.compile(r'<([A-Za-z_][\w.-]*):')


def used_namespaces(namespaces: dict, xml: str) -> dict:
    """The namespaces of the prefixes RDF/XML `xml`'s element names use, and rdf (rdf:RDF,
    rdf:about), in the order of `namespaces`: what a file of it declares. A validator may
    reject a declared but unused namespace (ENTSO-E headers: eumd)."""
    used = set(_ELEMENT_PREFIX.findall(xml)) | {'rdf'}
    return {prefix: uri for prefix, uri in namespaces.items() if prefix in used}


def rdf_xml_open(namespaces: dict) -> str:
    """Return the XML declaration and opening rdf:RDF element declaring the namespaces."""
    header = '<?xml version="1.0" encoding="utf-8"?>\n<rdf:RDF'
    for prefix, uri in namespaces.items():
        header += f' xmlns:{prefix}="{uri}"'
    return header + '>\n'


def property_to_xml(prop: Property, namespaces: dict, rdf_resource: str) -> str:
    """Render one Property as an RDF/XML property element."""
    tag = f'{_prefix(namespaces, prop.namespace)}:{prop.name}'
    if prop.kind == 'reference':
        return f'  <{tag} rdf:resource="{escape(_resource_iri(prop.value, rdf_resource))}"/>\n'
    if prop.kind == 'enum':
        return f'  <{tag} rdf:resource="{prop.namespace}{prop.value}"/>\n'
    if prop.kind == 'unit':
        # CIM XML values are plain numbers in base SI units, which CIMUnit stores
        return f'  <{tag}>{prop.value.value}</{tag}>\n'
    datatype = _literal_datatype(prop)
    attribute = f' rdf:datatype="{datatype}"' if datatype else ''
    return f'  <{tag}{attribute}>{escape(_literal_text(prop.value))}</{tag}>\n'


def object_to_xml(obj, namespaces: dict | None = None, write_identifier: bool | None = None,
                  attributes: tuple[str, ...] | None = None) -> str:
    """Render a CIM object as an RDF/XML element. namespaces defaults to the object's
    profile_namespaces. write_identifier: None writes the identifier where the profile
    declares it, True always, False never (see _identifier_tag). attributes: those to write
    (default: all serialized; a part's, see profile_objects)."""
    namespaces = namespaces or profile_namespaces([type(obj)])
    rdf_about, rdf_resource = rdf_xml_identifiers()
    # The class's own namespace: extension classes (e.g. gad:BatteryInfo) are not cim:
    tag = f'{_prefix(namespaces, obj.__namespace__)}:{obj.__class__.__name__}'
    xml = f'<{tag} {rdf_about}{rdf_identifier(obj)}">\n'
    identifier_tag = _identifier_tag(obj, namespaces, write_identifier)
    if identifier_tag is not None:
        xml += f'  <{identifier_tag}>{obj.uri()}</{identifier_tag}>\n'
    for prop in iter_properties(obj, attributes):
        xml += property_to_xml(_with_style_mrid(obj, prop), namespaces, rdf_resource)
    return xml + f'</{tag}>\n'


def _json_ld_reference(value) -> str:
    """'urn:uuid:<uuid>' for a CIM object or UUID text; any other reference IRI as written.
    The context types references {"@type": "@id"}, so the bare string is an IRI."""
    if isinstance(value, str) and not as_uuid(value):
        return validate_iri_text(value)
    return f'urn:uuid:{_reference_text(value, "552-NEW")}'


def _unit_text(value, unit: str | None) -> str:
    """A unit value as JSON-LD text (CGMES JSON-LD writes numbers as strings), in *unit*
    (None: its CIMUnit class's unit). A value kept in its own unit is written exactly, like
    CIM XML (4160.0 -> '4160'); a converted one to 15 digits, which drops the conversion's
    float noise (3.1752000000000002 -> '3.1752')."""
    number = value.value if unit is None else value.to(unit)
    if number != value.value:
        return format(number, '.15g')
    text = repr(number)
    return text[:-2] if text.endswith('.0') else text


def object_to_json_ld(obj, namespaces: dict | None = None, units: dict[str, str] | None = None,
                     write_identifier: bool | None = None, attributes: tuple[str, ...] | None = None) -> dict:
    """
    Render a CIM object as a JSON-LD node. Repeated properties become lists.
    namespaces defaults to the object's profile_namespaces. units maps 'Class.attribute'
    to the pint unit to write it in (from a units vocabulary); other unit values are
    written in their CIMUnit class's unit. write_identifier and attributes are as for
    object_to_xml.
    """
    namespaces = namespaces or profile_namespaces([type(obj)])
    units = units or {}
    # JSON-LD always identifies objects with urn:uuid: IRIs, as 552-NEW does
    node = {'@id': f'urn:uuid:{obj.uri()}',
            '@type': f'{_prefix(namespaces, obj.__namespace__)}:{obj.__class__.__name__}'}
    identifier_tag = _identifier_tag(obj, namespaces, write_identifier)
    if identifier_tag is not None:
        node[identifier_tag] = obj.uri()
    for prop in iter_properties(obj, attributes):
        prop = _with_style_mrid(obj, prop, '552-NEW')
        prefix = _prefix(namespaces, prop.namespace)
        key = f'{prefix}:{prop.name}'
        if prop.kind == 'reference':
            value = _json_ld_reference(prop.value)
        elif prop.kind == 'enum':
            value = f'{prefix}:{prop.value}'
        elif prop.kind == 'unit':
            value = _unit_text(prop.value, units.get(prop.name))
        else:
            value = _literal_text(prop.value)

        if key not in node:
            node[key] = value
        elif isinstance(node[key], list):
            node[key].append(value)
        else:
            node[key] = [node[key], value]
    return node


def _sparql_literal(text: str) -> str:
    """Quote text as a SPARQL string literal, escaping characters a "..." literal cannot hold."""
    for char, escaped in (('\\', '\\\\'), ('"', '\\"'), ('\n', '\\n'), ('\r', '\\r')):
        text = text.replace(char, escaped)
    return '"' + text + '"'


def object_to_sparql_triples(obj) -> list[str]:
    """Render a CIM object as SPARQL triple patterns using full IRIs."""
    if get_iec61970_552() == '552-NEW':
        rdf_resource = 'urn:uuid:'
    else:
        rdf_resource = f'{get_url()}#'
    subject = f'<{rdf_resource}{rdf_identifier(obj)}>'
    triples = [f'{subject} a <{get_namespace()}{obj.__class__.__name__}> .']
    for prop in iter_properties(obj):
        prop = _with_style_mrid(obj, prop)
        predicate = f'<{prop.namespace}{prop.name}>'
        if prop.kind == 'reference':
            value = f'<{_resource_iri(prop.value, rdf_resource)}>'
        elif prop.kind == 'enum':
            value = f'<{prop.namespace}{prop.value}>'
        elif prop.kind == 'unit':
            value = _sparql_literal(str(prop.value.value))
        else:
            value = _sparql_literal(_literal_text(prop.value))
            datatype = _literal_datatype(prop)
            if datatype:
                value += f'^^<{datatype}>'
        triples.append(f'{subject} {predicate} {value} .')
    return triples
