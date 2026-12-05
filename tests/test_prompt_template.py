"""Conformance checks for standalone, synchronous template application."""

from contextlib import redirect_stderr
from io import StringIO
import unittest

import agent_proc as api


class PromptTemplateTests(unittest.TestCase):
    def test_default_delimiter_replaces_repeated_keys_and_ignores_extras(self) -> None:
        template = api.LLMPromptTemplate(
            api.LLMPromptTemplateConfig(values={"name": "Ada", "unused": "ignored"})
        )
        self.assertEqual(template.apply("[[name]] meets [[name]]"), "Ada meets Ada")
        self.assertEqual(template.apply("No placeholders"), "No placeholders")

    def test_factory_preserves_subclass_identity(self) -> None:
        class Template(api.LLMPromptTemplate):
            pass

        template = Template.init(api.LLMPromptTemplateConfig(values={"name": "Ada"}))
        self.assertIsInstance(template, Template)
        self.assertEqual(template.apply("[[name]]"), "Ada")

    def test_custom_delimiters_are_literal(self) -> None:
        template = api.LLMPromptTemplate(
            api.LLMPromptTemplateConfig(values={"path": r"\group\1"}, delimiter=("${", "}"))
        )
        self.assertEqual(template.apply(r"Path: ${path} and [[path]]"), r"Path: \group\1 and [[path]]")

    def test_template_copies_input_values(self) -> None:
        values = {"name": "first"}
        template = api.LLMPromptTemplate(api.LLMPromptTemplateConfig(values=values))
        values["name"] = "changed"
        self.assertEqual(template.apply("[[name]]"), "first")

    def test_numeric_values_use_python_conversion(self) -> None:
        values = {"count": -3, "temperature": 2.0, "rate": 0.125}
        template = api.LLMPromptTemplate(api.LLMPromptTemplateConfig(values=values))
        self.assertEqual(template.apply("[[count]], [[temperature]], [[rate]]"), "-3, 2.0, 0.125")

    def test_keys_are_not_trimmed_and_can_span_lines(self) -> None:
        values = {" key ": "spaced", "key": "plain", "two\nlines": "joined"}
        template = api.LLMPromptTemplate(api.LLMPromptTemplateConfig(values=values))
        self.assertEqual(template.apply("[[ key ]]|[[key]]|[[two\nlines]]"), "spaced|plain|joined")

    def test_replacement_does_not_expand_placeholders_inside_values(self) -> None:
        values = {"outer": "[[inner]]", "inner": "do not expand"}
        template = api.LLMPromptTemplate(api.LLMPromptTemplateConfig(values=values))
        self.assertEqual(template.apply("[[outer]]"), "[[inner]]")

    def test_missing_key_is_strict_by_default(self) -> None:
        template = api.LLMPromptTemplate()
        with self.assertRaises(api.LLMPromptTemplateError) as caught:
            template.apply("Hello [[missing]]")
        self.assertEqual(caught.exception.type, "TEMPLATE_VALUE_NOT_FOUND")
        self.assertEqual(caught.exception.code, 1002)
        self.assertEqual(caught.exception.data["key"], "missing")

    def test_non_strict_mode_preserves_unresolved_placeholders(self) -> None:
        config = api.LLMPromptTemplateConfig(values={"known": "value"}, strict=False)
        template = api.LLMPromptTemplate(config)
        self.assertEqual(template.apply("[[known]] / [[unknown]]"), "value / [[unknown]]")

    def test_invalid_delimiters_fail_during_construction(self) -> None:
        for delimiter in (("", ">>"), ("<<", ""), ("x", "x"), ("<<",), ("<<", 7)):
            with self.subTest(delimiter=delimiter):
                with self.assertRaises(api.LLMPromptTemplateError) as caught:
                    api.LLMPromptTemplate(api.LLMPromptTemplateConfig(delimiter=delimiter))
                self.assertEqual(caught.exception.type, "INVALID_OPTIONS")
                self.assertEqual(caught.exception.code, 1001)


class PromptTemplateErrorTests(unittest.TestCase):
    def test_error_data_is_shallow_read_only(self) -> None:
        diagnostics: dict[str, object] = {"key": "name", "nested": ["detail"]}
        error = api.LLMPromptTemplateError("TEMPLATE_VALUE_NOT_FOUND", "Missing name", diagnostics)
        self.assertIsInstance(error, Exception)
        self.assertEqual(str(error), "Missing name")
        self.assertEqual(error.data["key"], "name")
        self.assertIs(error.data["nested"], diagnostics["nested"])
        with self.assertRaises(TypeError):
            error.data["key"] = "changed"

    def test_custom_error_formatter_receives_instance_and_returns_printed_text(self) -> None:
        error = api.LLMPromptTemplateError("INVALID_OPTIONS", "Invalid delimiter")
        seen: list[Exception] = []

        def formatter(value: Exception) -> str:
            seen.append(value)
            return "template diagnostic"

        stderr = StringIO()
        with redirect_stderr(stderr):
            text = error.log(formatter)
        self.assertEqual(seen, [error])
        self.assertEqual(text, "template diagnostic")
        self.assertEqual(stderr.getvalue(), "template diagnostic\n")
