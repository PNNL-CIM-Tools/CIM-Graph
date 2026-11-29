"""Writing a graph of a merged profile (cim18v17) in one of its parts (cim18v17.connectivity_unbalanced)
writes only that part's triples: the attributes its classes declare, abstract ones included
(Conductor.length), of the objects of the classes it lists and of any other object with a value for
one of them (a location part's PowerSystemResource.Location). Each file conforms to its part alone,
and the part files read back together as the whole graph."""
import json
from collections import defaultdict
from types import SimpleNamespace

import pytest
from cimprofiles.jsonld import profile_jsonld

from cimgraph.core import get_cim_profile
from cimgraph.databases import JSONLDFile, XMLFile
from cimgraph.utils.write_json import write_json_ld
from cimgraph.utils.write_xml import write_graph_xml

PROFILE = 'cimprofiles.cim18.cim18v17'
cim = pytest.importorskip(PROFILE)
connectivity = pytest.importorskip(f'{PROFILE}.connectivity_unbalanced')
electrical = pytest.importorskip(f'{PROFILE}.electrical_balanced')
location = pytest.importorskip(f'{PROFILE}.location')


@pytest.fixture
def network(monkeypatch):
    """A line between two connectivity nodes; its length is connectivity, its impedance electrical."""
    monkeypatch.setenv('CIMG_CIM_PROFILE', PROFILE)
    monkeypatch.setenv('CIMG_IEC61970_552', '552-NEW')
    get_cim_profile.cache_clear()
    base_voltage = cim.BaseVoltage(name='bv', nominalVoltage=cim.Voltage(12.47, 'kV'))
    line = cim.ACLineSegment(name='line', length=cim.Length(1.2, 'km'), r=cim.Resistance(0.3),
                             x=cim.Reactance(0.6), BaseVoltage=base_voltage)
    nodes = [cim.ConnectivityNode(name=f'node{i}') for i in (1, 2)]
    terminals = [cim.Terminal(name=f't{i}', sequenceNumber=i, ConductingEquipment=line, ConnectivityNode=node)
                 for i, node in enumerate(nodes, start=1)]
    graph = defaultdict(dict)
    for obj in (base_voltage, line, *nodes, *terminals):
        graph[type(obj)][obj.identifier] = obj
    yield SimpleNamespace(graph=graph, cim=cim, line=line, base_voltage=base_voltage)
    get_cim_profile.cache_clear()


def _element(text, obj):
    """The RDF/XML element of an object."""
    return text.split(f'rdf:about="urn:uuid:{obj.uri()}"')[1].split('\n</')[0]


def test_a_part_writes_only_its_triples(network, tmp_path):
    connectivity_file, electrical_file = tmp_path / 'connectivity.xml', tmp_path / 'electrical.xml'
    write_graph_xml(network.graph, str(connectivity_file), profile=connectivity)
    write_graph_xml(network.graph, str(electrical_file), profile=electrical)

    line = _element(connectivity_file.read_text(), network.line)
    assert '<cim:Conductor.length>1200.0</cim:Conductor.length>' in line
    assert f'<cim:ConductingEquipment.BaseVoltage rdf:resource="urn:uuid:{network.base_voltage.uri()}"/>' in line
    assert 'ACLineSegment.r' not in line
    assert '<cim:Terminal ' in connectivity_file.read_text()

    text = electrical_file.read_text()
    line = _element(text, network.line)
    assert '<cim:ACLineSegment.r>0.3</cim:ACLineSegment.r>' in line
    assert 'Conductor.length' not in line
    # Terminal and ConnectivityNode are not classes of the electrical part
    assert '<cim:Terminal ' not in text and '<cim:ConnectivityNode ' not in text


def test_a_part_writes_its_abstract_classes_attributes_of_objects_with_values(network, tmp_path):
    """The location part lists no ACLineSegment; its PowerSystemResource declares Location."""
    network.line.Location = cim.Location(name='pole')
    network.graph[cim.Location][network.line.Location.identifier] = network.line.Location
    filename = tmp_path / 'location.xml'
    write_graph_xml(network.graph, str(filename), profile=location)

    text = filename.read_text()
    line = _element(text, network.line)
    assert f'<cim:PowerSystemResource.Location rdf:resource="urn:uuid:{network.line.Location.uri()}"/>' in line
    assert '<cim:IdentifiedObject.name>line</cim:IdentifiedObject.name>' in line
    assert 'Conductor.length' not in line
    # Nothing but names of a base voltage or a node is in the location part
    assert '<cim:BaseVoltage ' not in text and '<cim:ConnectivityNode ' not in text


def test_a_part_writes_the_naming_of_what_it_lists(network, tmp_path):
    """The asset part's IdentifiedObject declares no name; its Brace objects are still named."""
    asset = pytest.importorskip(f'{PROFILE}.asset')
    brace = cim.Brace(mRID='brace-1', name='brace', description='crossarm brace')
    network.graph[cim.Brace][brace.identifier] = brace
    filename = tmp_path / 'asset.xml'
    write_graph_xml(network.graph, str(filename), profile=asset)
    element = _element(filename.read_text(), brace)
    for tag, value in (('mRID', 'brace-1'), ('name', 'brace'), ('description', 'crossarm brace')):
        assert f'<cim:IdentifiedObject.{tag}>{value}</cim:IdentifiedObject.{tag}>' in element


def _has_published_documents(part) -> bool:
    try:
        profile_jsonld(part.__name__)
    except KeyError:
        return False
    return True


@pytest.mark.skipif(not _has_published_documents(connectivity),
                    reason='cim-profiles profile_jsonld does not resolve part packages yet')
def test_a_part_file_conforms_to_its_part(network, tmp_path):
    filename = tmp_path / 'connectivity.jsonld'
    write_json_ld(network, str(filename), profile=connectivity)
    document = json.loads(filename.read_text())
    part = profile_jsonld('cim18v17.connectivity_unbalanced')
    assert document['@context'] == part['context']
    assert document['dct:conformsTo'] == part['conventions']['si']
    assert document['dcat:distribution']['dct:conformsTo'] == part['conventions']['si']
    (line,) = [node for node in document['@graph'] if node['@type'] == 'cim:ACLineSegment']
    assert line['cim:Conductor.length'] == '1200' and 'cim:ACLineSegment.r' not in line


def test_part_files_read_back_as_the_graph(network, tmp_path):
    xml_files = [str(tmp_path / f'{part.__name__}.xml') for part in (connectivity, electrical)]
    json_files = [str(tmp_path / f'{part.__name__}.jsonld') for part in (connectivity, electrical)]
    for part, xml_file, json_file in zip((connectivity, electrical), xml_files, json_files):
        write_graph_xml(network.graph, xml_file, profile=part)
        write_json_ld(network, json_file, profile=part)

    for connection in (XMLFile(xml_files), JSONLDFile(json_files)):
        graph = connection.create_new_graph(container=None)
        line = graph[cim.ACLineSegment][network.line.identifier]
        assert (line.length.to('km'), line.r.to('ohm'), line.x.to('ohm')) == pytest.approx((1.2, 0.3, 0.6))
        assert line.BaseVoltage is graph[cim.BaseVoltage][network.base_voltage.identifier]
        assert {terminal.sequenceNumber for terminal in line.Terminals} == {1, 2}
