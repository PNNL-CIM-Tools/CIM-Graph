from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

from cimprofiles.jsonld.build import profile_classes

from cimgraph.core.serialization import object_to_json_ld, profile_namespaces, profile_objects
from cimgraph.utils.dataset_header import (check_header_prefixes, dataset_header,
                                           profile_context_and_units)

if TYPE_CHECKING:
    from cimgraph.models.graph_model import GraphModel

_log = logging.getLogger(__name__)


def write_json_ld(network: GraphModel, filename: str, indent: int = 4,
                  convention: str | None = None, header: dict | None = None,
                  contexts: list[str | dict] | None = None, write_identifier: bool | None = None,
                  profile=None) -> None:
    """
    Write the network graph to a JSON-LD file in the ENTSO-E metadata layout: the
    top-level map is the dcat:Dataset header (see dataset_header) and its @graph, a
    named graph, holds the objects. As in the CGMES draft style, @context is the profile's
    published context URL, references are "urn:uuid:..." strings, and numbers are strings
    in the units of a units convention (see cimprofiles.jsonld), which the header's
    dcat:distribution names in dct:conformsTo.

    With a part of the network's merged profile as `profile` (cim18v17.connectivity_unbalanced),
    only the triples of that part are written (see profile_objects), with the part's context
    and units vocabulary, so the file conforms to that part alone.

    Args:
        network (GraphModel): The network graph to be written.
        filename: Output file path.
        indent: JSON indentation.
        convention: Units convention name (e.g. 'si', 'distribution', 'cgmes'); default:
            the profile's default convention.
        header: Properties added to (or replacing) those of the dcat:Dataset header. With
            dct:identifier, @id and dct:issued set, the output depends only on the graph, the
            header and the model scope (dct:title, md:Model.modelingAuthoritySet, unless set).
        contexts: Further contexts (URLs or inline maps) defining the header's other
            prefixes, written after the profile's context.
        write_identifier: None writes each object's identifier where the profile declares it
            (CIM18's cim:Identity.identifier; dct:identifier on md:Model), True always, False never.
        profile: The CIM profile to write the graph in (default: the network's): its profile
            module, or a part of it, which writes only that part's triples.
    """
    profile = profile or network.cim
    written = profile_objects(network.graph, profile)
    namespaces = profile_namespaces(network.graph if profile is None else profile_classes(profile))
    profile_context, vocabularies, units = profile_context_and_units(profile, convention)
    context = [profile_context, *(contexts or [])]
    dataset = dataset_header(vocabularies, header)
    check_header_prefixes(context, namespaces, dataset)

    nodes = []
    for cim_class, attributes, objects in written:
        for obj in objects:
            nodes.append(object_to_json_ld(obj, namespaces, units, write_identifier, attributes))
        _log.info(f'wrote {len(objects)} {cim_class.__name__} objects')

    document = {'@context': context[0] if len(context) == 1 else context, **dataset, '@graph': nodes}
    with open(filename, 'w', encoding='utf-8') as f:
        json.dump(document, f, indent=indent)
