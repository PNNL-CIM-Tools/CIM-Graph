"""CIM18 declares Identity.identifier (cim:Identity.identifier), so its writers write it by
default; CIM16 and CIM17 do not. The profile's Identity subclasses cimprofiles' core Identity
to give the field its namespace; objects still compare, hash and read back by identifier."""
import json
from collections import defaultdict

import pytest

from cimgraph.core import get_cim_profile
from cimgraph.core.serialization import object_to_json_ld, object_to_xml, profile_namespaces
from cimgraph.databases import JSONLDFile, XMLFile
from cimgraph.utils.write_xml import write_graph_xml

PROFILE = 'cimprofiles.cim18.cim18v17'
cim = pytest.importorskip(PROFILE)
pytestmark = pytest.mark.skipif(
    cim.Identity.__dataclass_fields__['identifier'].metadata.get('namespace') is None,
    reason='cim-profiles has no CIM18 Identity.identifier yet')


@pytest.fixture
def line(monkeypatch):
    monkeypatch.setenv('CIMG_CIM_PROFILE', PROFILE)
    monkeypatch.setenv('CIMG_IEC61970_552', '552-NEW')
    get_cim_profile.cache_clear()
    yield cim.ACLineSegment(name='line1')
    get_cim_profile.cache_clear()


def test_cim18_writes_its_identifier(line):
    namespaces = profile_namespaces([type(line)])
    assert f'<cim:Identity.identifier>{line.uri()}</cim:Identity.identifier>' in object_to_xml(line, namespaces)
    assert object_to_json_ld(line, namespaces)['cim:Identity.identifier'] == line.uri()
    assert 'Identity.identifier' not in object_to_xml(line, namespaces, write_identifier=False)
    assert 'cim:Identity.identifier' not in object_to_json_ld(line, namespaces, write_identifier=False)


def test_profile_identity_keeps_identifier_equality(line):
    same = cim.ACLineSegment(identifier=line.identifier)
    assert same == line and hash(same) == hash(line)
    assert {line: 'a'}[same] == 'a'


def test_cim18_identifier_reads_back(line, tmp_path):
    graph = defaultdict(dict)
    graph[cim.ACLineSegment][line.identifier] = line
    xml_file, json_file = tmp_path / 'line.xml', tmp_path / 'line.jsonld'
    write_graph_xml(graph, str(xml_file))
    namespaces = profile_namespaces(graph)
    json_file.write_text(json.dumps({'@context': namespaces, '@graph': [object_to_json_ld(line, namespaces)]}),
                         encoding='utf-8')
    for connection in (XMLFile(str(xml_file)), JSONLDFile(str(json_file))):
        (read,) = connection.create_new_graph(container=None)[cim.ACLineSegment].values()
        assert read.identifier == line.identifier and read.name == 'line1'
