"""XMLFile(convention=...) reads numbers in a units convention the profile publishes (CGMES:
kV, km), not base SI; without one, every number is in its CIMUnit's base unit."""
import pytest

from cimgraph.core import get_cim_profile
from cimgraph.databases import XMLFile

BASE_VOLTAGE = '2dd90169-dfd2-11e9-a8f7-b8ca3a8a7a0e'
LINE = '2dd901a1-dfd2-11e9-a8f7-b8ca3a8a7a0e'
CGMES_XML = f'''<?xml version="1.0" encoding="utf-8"?>
<rdf:RDF xmlns:cim="http://iec.ch/TC57/CIM100#"
    xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<cim:BaseVoltage rdf:ID="_{BASE_VOLTAGE}">
  <cim:BaseVoltage.nominalVoltage>132</cim:BaseVoltage.nominalVoltage>
</cim:BaseVoltage>
<cim:ACLineSegment rdf:ID="_{LINE}">
  <cim:Conductor.length>97.1427154541016</cim:Conductor.length>
  <cim:ACLineSegment.r>5.2794723510742</cim:ACLineSegment.r>
  <cim:ACLineSegment.bch>0.0001457759354</cim:ACLineSegment.bch>
</cim:ACLineSegment>
</rdf:RDF>
'''


@pytest.fixture
def cgmes_file(monkeypatch, tmp_path):
    """A CGMES 3.0 file (its 'cgmes' convention: kV, km; r in ohm, bch in S), read with units."""
    monkeypatch.setenv('CIMG_CIM_PROFILE', 'cgmes_3_0_0')
    monkeypatch.setenv('CIMG_NAMESPACE', 'http://iec.ch/TC57/CIM100#')
    monkeypatch.setenv('CIMG_IEC61970_552', 'CGMES')
    monkeypatch.setenv('CIMG_USE_UNITS', 'true')
    get_cim_profile.cache_clear()
    filename = tmp_path / 'cgmes.xml'
    filename.write_text(CGMES_XML, encoding='utf-8')
    yield str(filename)
    get_cim_profile.cache_clear()


def _read(filename, **options):
    connection = XMLFile(filename, **options)
    graph = connection.create_new_graph(container=None)
    (base_voltage,) = graph[connection.cim.BaseVoltage].values()
    (line,) = graph[connection.cim.ACLineSegment].values()
    return base_voltage, line


def test_a_convention_gives_the_units_of_the_numbers(cgmes_file):
    base_voltage, line = _read(cgmes_file, convention='cgmes')
    assert base_voltage.nominalVoltage.to('kV') == pytest.approx(132)
    assert line.length.to('km') == pytest.approx(97.1427154541016)
    # Unchanged: the convention writes these in base SI
    assert line.r.to('ohm') == pytest.approx(5.2794723510742)
    assert line.bch.to('S') == pytest.approx(0.0001457759354)


def test_without_a_convention_numbers_are_base_si(cgmes_file):
    base_voltage, line = _read(cgmes_file)
    assert base_voltage.nominalVoltage.to('V') == pytest.approx(132)
    assert line.length.to('m') == pytest.approx(97.1427154541016)


def test_an_unknown_convention_raises(cgmes_file):
    with pytest.raises(ValueError, match="Unknown units convention 'distribution'"):
        XMLFile(cgmes_file, convention='distribution')
