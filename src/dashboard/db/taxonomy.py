"""CRUD helpers for the taxonomy table"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from dashboard.db.crud import CRUDBase

from .data_model import Taxonomy


def taxon_label(taxonomy: Taxonomy) -> str:
    """Name of a taxon in the annotation editor: its scientific name, or, for a taxon
    without a genus (e.g. "rodent"), its common name or else its lowest known rank."""

    genus, species = taxonomy.genus, taxonomy.species or ""
    if genus:
        # species may hold the epithet ("rattus") or the full binomial ("Rattus rattus")
        if species.startswith(genus + " "):
            return species
        return f"{genus} {species}".strip()
    return (
        taxonomy.common_name
        or taxonomy.family
        or taxonomy.order
        or taxonomy.class_name
        or taxonomy.phylum
        or taxonomy.kingdom
        or "unknown"
    )


class TaxonomyCRUD(CRUDBase[Taxonomy]):
    """CRUD helper for the taxonomy table."""

    # inherit all methods from CRUDBase
    def __init__(self):
        super().__init__(Taxonomy)

    def labels(self, session: Session) -> list[str]:
        """Return the labels (see taxon_label) a user can choose from, in alphabetical
        order, ignoring upper and lower case."""

        labels = {taxon_label(taxonomy) for taxonomy in self.select(session)}
        return sorted(labels, key=lambda label: (label.lower(), label))

    def get_by_label(self, session: Session, label: str) -> Taxonomy | None:
        """Return the taxon with a label (see taxon_label), the oldest one if several
        have the same, or None."""

        taxa = session.scalars(select(Taxonomy).order_by(Taxonomy.id))
        return next((taxon for taxon in taxa if taxon_label(taxon) == label), None)


# create instance of TaxonomyCRUD to be used in other modules
taxonomy_crud = TaxonomyCRUD()
