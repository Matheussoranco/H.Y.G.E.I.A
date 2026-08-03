"""Analysis package: robust statistics, trends, anomalies, correlations, ranges."""

from hygeia.analysis.anomaly import Anomaly, OutOfRange, check_reference, detect
from hygeia.analysis.anomaly import scan as scan_anomalies
from hygeia.analysis.correlate import Correlation, correlate
from hygeia.analysis.correlate import scan as scan_correlations
from hygeia.analysis.reference import Assessment, ReferenceRange, evaluate, range_for
from hygeia.analysis.trends import Trend, daily_series, trend, trends_for

__all__ = [
    "Anomaly",
    "Assessment",
    "Correlation",
    "OutOfRange",
    "ReferenceRange",
    "Trend",
    "check_reference",
    "correlate",
    "daily_series",
    "detect",
    "evaluate",
    "range_for",
    "scan_anomalies",
    "scan_correlations",
    "trend",
    "trends_for",
]
