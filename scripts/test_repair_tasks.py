import json
import tempfile
import unittest
from pathlib import Path

from repair_tasks import parse_documents, merge_documents, recover


class JsonRecoveryTests(unittest.TestCase):
    def test_reads_concatenated_documents_and_deduplicates(self):
        raw = (
            '{"tasks":[{"task_id":"a","comment":"first"}]}'
            '\n{"tasks":[{"task_id":"a","comment":"duplicate"},{"task_id":"b"}]}'
        )
        docs, parse_warnings = parse_documents(raw)
        merged, merge_warnings = merge_documents(docs)
        self.assertEqual(len(docs), 2)
        self.assertEqual([x.get("task_id") for x in merged["tasks"]], ["a", "b"])
        self.assertTrue(any("Дубликат" in x for x in merge_warnings))
        self.assertEqual(parse_warnings, [])

    def test_resyncs_to_next_column_zero_root_after_broken_document(self):
        raw = '{"tasks":[{"task_id":"broken"}]\n{"tasks":[{"task_id":"good"}]}'
        docs, warnings = parse_documents(raw)
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0]["tasks"][0]["task_id"], "good")
        self.assertTrue(warnings)

    def test_does_not_treat_indented_nested_object_as_new_document(self):
        raw = '{\n  "tasks": [\n    {"task_id": "nested"}\n  ],\n  "broken": }'
        docs, warnings = parse_documents(raw)
        self.assertEqual(docs, [])
        self.assertTrue(warnings)

    def test_preview_does_not_modify_source(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "tasks.json"
            original = '{"tasks":[{"task_id":"x"}]}'
            source.write_text(original, encoding="utf-8")
            result = recover(source)
            self.assertEqual(source.read_text(encoding="utf-8"), original)
            self.assertEqual(result["tasks"], 1)
            self.assertIsNone(result["written"])

    def test_output_writes_separate_valid_file(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "tasks.json"
            output = Path(folder) / "recovered.json"
            source.write_text('{"tasks":[{"task_id":"x"}]}', encoding="utf-8")
            recover(source, output=output)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["tasks"][0]["task_id"], "x")
            self.assertTrue(source.exists())

    def test_apply_requires_accept_loss_when_warnings_exist(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "tasks.json"
            source.write_text('{"tasks":[{"task_id":"x"}]}\nnot-json', encoding="utf-8")
            with self.assertRaises(ValueError):
                recover(source, apply=True)
            self.assertEqual(source.read_text(encoding="utf-8").endswith("not-json"), True)

    def test_apply_makes_backup_and_replaces_atomically(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "tasks.json"
            source.write_text('{"tasks":[{"task_id":"x"}]}', encoding="utf-8")
            result = recover(source, apply=True)
            self.assertTrue(Path(result["backup"]).exists())
            self.assertEqual(json.loads(source.read_text(encoding="utf-8"))["tasks"][0]["task_id"], "x")

    def test_anonymous_distinct_tasks_are_not_collapsed(self):
        docs = [{"tasks":[{"comment":"one"},{"comment":"two"},{"comment":"one"}]}]
        merged, warnings = merge_documents(docs)
        self.assertEqual(len(merged["tasks"]), 2)
        self.assertEqual(len(warnings), 1)


if __name__ == "__main__":
    unittest.main()
