import pytest
from sqlalchemy.exc import IntegrityError

from dashboard.db import taxonomy_crud
from dashboard.db.data_model import Taxonomy
from dashboard.db.taxonomy import taxon_label


def test_is_predator_defaults_to_not_assessed(created_taxonomy):
    assert created_taxonomy().is_predator is None


def test_is_predator_can_be_set(get_session, created_taxonomy):
    taxonomy = created_taxonomy()

    updated = taxonomy_crud.update(get_session, taxonomy.id, is_predator=True)

    assert updated.is_predator is True


def test_filter_by_is_predator(get_session, created_multi_taxonomies):
    not_assessed, prey = created_multi_taxonomies()

    assert taxonomy_crud.filter(get_session, is_predator=False) == [prey]
    assert taxonomy_crud.filter(get_session, is_predator=None) == [not_assessed]
    assert taxonomy_crud.filter(get_session, is_predator=True) == []


def test_taxa_without_genus_are_told_apart_by_their_other_names(get_session):
    rodent = {"class_name": "mammalia", "order": "rodentia", "common_name": "rodent"}
    muridae = {"class_name": "mammalia", "order": "rodentia", "family": "muridae"}

    assert taxonomy_crud.add(get_session, **rodent).genus is None
    taxonomy_crud.add(get_session, **muridae)

    assert len(taxonomy_crud.select(get_session)) == 2


@pytest.mark.parametrize(
    "names",
    [
        {"order": "rodentia", "common_name": "rodent"},
        {"genus": "Rattus", "species": "rattus"},
    ],
)
def test_same_taxon_cannot_be_added_twice(get_session, names):
    taxonomy_crud.add(get_session, **names, is_predator=False)

    # the empty fields count as equal, and is_predator doesn't make it another taxon
    with pytest.raises(IntegrityError):
        taxonomy_crud.add(get_session, **names, is_predator=True)


@pytest.mark.parametrize(
    ("names", "label"),
    [
        ({"genus": "Rattus", "species": "rattus"}, "Rattus rattus"),
        ({"genus": "Rattus", "species": "Rattus rattus"}, "Rattus rattus"),
        ({"genus": "Rattus", "common_name": "rats"}, "Rattus"),
        ({"order": "rodentia", "common_name": "rodent"}, "rodent"),
        ({"order": "rodentia", "family": "muridae"}, "muridae"),
        ({"class_name": "mammalia"}, "mammalia"),
        ({}, "unknown"),
    ],
)
def test_taxon_label(names, label):
    assert taxon_label(Taxonomy(**names)) == label


def test_labels_are_unique_and_find_the_oldest_taxon(get_session):
    rodent = taxonomy_crud.add(get_session, order="rodentia", common_name="rodent")
    taxonomy_crud.add(get_session, class_name="mammalia", common_name="rodent")
    taxonomy_crud.add(get_session, genus="Mus", species="musculus")

    assert taxonomy_crud.labels(get_session) == ["Mus musculus", "rodent"]
    assert taxonomy_crud.get_by_label(get_session, "rodent") is rodent
    assert taxonomy_crud.get_by_label(get_session, "musculus") is None
