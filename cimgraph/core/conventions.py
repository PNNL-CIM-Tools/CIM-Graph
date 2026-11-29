"""The units conventions a profile publishes with its JSON-LD documents (cimprofiles.jsonld):
the units vocabularies that give, per property, the unit its numbers are written in."""
from __future__ import annotations

from cimprofiles.jsonld import load_vocabulary_units, profile_jsonld


def profile_documents(profile) -> dict | None:
    """The published JSON-LD documents of a profile module (profile_jsonld), or None for a
    runtime-merged profile, which has none."""
    try:
        return profile_jsonld(profile.__name__)
    except KeyError:
        return None


def convention_vocabularies(profile, convention: str | None) -> list[str]:
    """The units vocabulary IRIs of a profile's convention (None: its default convention).
    A runtime-merged profile has none. Naming a convention it does not publish raises."""
    documents = profile_documents(profile)
    if documents is None:
        if convention is not None:
            raise ValueError(f'{profile.__name__} has no published units conventions')
        return []
    convention = convention or documents['default']
    if convention not in documents['conventions']:
        raise ValueError(f'Unknown units convention {convention!r}; '
                         f'{profile.__name__} has {", ".join(documents["conventions"])}')
    return documents['conventions'][convention]


def vocabularies_units(vocabularies: list[str]) -> dict[str, str]:
    """{'Class.attribute': pint unit} of units vocabularies, e.g. {'BaseVoltage.nominalVoltage': 'kV'}."""
    units = {}
    for iri in vocabularies:
        units.update(load_vocabulary_units(iri))
    return units
