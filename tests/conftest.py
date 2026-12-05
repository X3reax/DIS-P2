import pytest

from fixtures.scenario import test_databases


@pytest.fixture(scope="session", autouse=True)
def prepare_test_databases(test_databases):
    test_databases.reset()


@pytest.fixture
def isolated_kafka_topic(monkeypatch):
    from lumigrid.config import Settings
    from lumigrid.ingestion import consumer as ingestion_consumer

    def test_topic(settings):
        region = settings.region_id.lower().replace("-", "_")
        return f"readings.test.{region}"

    monkeypatch.setattr(Settings, "kafka_topic_readings", property(test_topic))

    original_create_consumer = ingestion_consumer.create_kafka_consumer

    def create_logged_consumer(topic, servers, max_retries=15):
        consumer = original_create_consumer(topic, servers, max_retries)
        original_poll = consumer.poll

        def poll_and_log(*args, **kwargs):
            messages = original_poll(*args, **kwargs)
            result = {
                f"{partition.topic}[{partition.partition}]": len(records)
                for partition, records in messages.items()
            }
            print(f"Kafka test poll result: {result}")
            return messages

        consumer.poll = poll_and_log
        return consumer

    monkeypatch.setattr(
        ingestion_consumer,
        "create_kafka_consumer",
        create_logged_consumer,
    )
