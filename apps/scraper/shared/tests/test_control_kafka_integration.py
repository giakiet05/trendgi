"""Verify pause/cancel buffer preservation against an isolated Kafka broker."""

import json
import os
import time
import unittest
from uuid import uuid7

from confluent_kafka import Consumer
from confluent_kafka.admin import AdminClient, NewTopic
from scraper_shared.batches import PollBatches
from scraper_shared.control import PollControl, PollCancelled, checkpoint
from scraper_shared.kafka import KafkaConfig, KafkaPublisher
from test_shared import raw_event


@unittest.skipUnless(os.getenv("CONTROL_INTEGRATION_KAFKA"), "An isolated control-test Kafka broker is required")
class ControlKafkaIntegrationTests(unittest.TestCase):
    """Exercise actual broker acknowledgment without contacting a social platform."""

    def test_cancel_flushes_retained_buffer_once(self) -> None:
        """Completed items survive a cancelled collector boundary with confirmed counts."""
        broker = os.environ["CONTROL_INTEGRATION_KAFKA"]
        admin = AdminClient({"bootstrap.servers":broker})
        for future in admin.create_topics([NewTopic("raw-news",1,1)]).values():
            try:
                future.result(timeout=20)
            except Exception as error:
                if "TOPIC_ALREADY_EXISTS" not in str(error):
                    raise
        publisher = KafkaPublisher(KafkaConfig(broker,"control-integration-test",20))
        consumer = Consumer({"bootstrap.servers":broker,"group.id":"control-test-"+str(uuid7()),"auto.offset.reset":"earliest","enable.auto.commit":False})
        first, second = raw_event(), raw_event()
        first["event_id"], second["event_id"] = str(uuid7()), str(uuid7())
        first["external_id"], second["external_id"] = "control-first", "control-second"
        control = PollControl()
        control.start()
        try:
            with control.bind():
                batch = PollBatches(publisher,None,time.monotonic()+30)
                batch.add(first)
                batch.add(first)
                batch.add(second)
                control.request("cancel",1)
                with self.assertRaises(PollCancelled):
                    checkpoint()
                batch.flush()
                batch.flush()
                self.assertEqual(batch.counts.items_published,2)
            consumer.subscribe(["raw-news"])
            received = []
            deadline = time.monotonic()+20
            wanted = {first["event_id"],second["event_id"]}
            while time.monotonic()<deadline and len(received)<2:
                message = consumer.poll(0.2)
                if message is None:
                    continue
                if message.error():
                    self.fail(str(message.error()))
                value = json.loads(message.value())
                if value["event_id"] in wanted:
                    received.append(value["event_id"])
            self.assertEqual(set(received),wanted)
            self.assertEqual(len(received),2)
        finally:
            consumer.close()
            publisher.close()
