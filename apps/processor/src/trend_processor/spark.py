"""Create the Spark session used by Spark-backed steps."""

from __future__ import annotations

from pyspark.sql import SparkSession

from trend_processor.config import Settings
from trend_processor.signals import signals_deferred


def create_spark(settings: Settings) -> SparkSession:
    """Build or reuse a Spark session for local or cluster execution.

    Args:
        settings: Processor settings (master URL and connector JARs).

    Returns:
        Active Spark session.
    """

    builder = (
        SparkSession.builder.master(settings.spark_master)
        .appName("trend-processor")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.ui.showConsoleProgress", "false")
    )
    # Applied before the JVM starts, so driver memory and other launch-time properties take effect.
    for key, value in settings.spark_conf:
        builder = builder.config(key, value)
    if settings.spark_jars:
        # Shipped to executors automatically, so cluster workers need no separate JAR install.
        builder = builder.config("spark.jars", ",".join(settings.spark_jars))
    # A signal during gateway launch would orphan the JVM; handle it once startup is done.
    with signals_deferred():
        return builder.getOrCreate()
