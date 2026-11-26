from ingestion.connectors.aggregator import AcademicSearchAggregator
from ingestion.connectors.arxiv import ArxivConnector
from ingestion.connectors.base import BaseSearchConnector, normalize_doi
from ingestion.connectors.core_api import CoreConnector
from ingestion.connectors.crossref import CrossrefConnector
from ingestion.connectors.jstage import JStageConnector
from ingestion.connectors.lens import LensConnector
from ingestion.connectors.openalex import OpenAlexConnector
from ingestion.connectors.semantic_scholar import SemanticScholarConnector
from ingestion.connectors.unpaywall import UnpaywallConnector

__all__ = [
    "AcademicSearchAggregator",
    "ArxivConnector",
    "BaseSearchConnector",
    "CoreConnector",
    "CrossrefConnector",
    "JStageConnector",
    "LensConnector",
    "OpenAlexConnector",
    "SemanticScholarConnector",
    "UnpaywallConnector",
    "normalize_doi",
]
