"""Structured AST extraction models."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from talent_assignment.shared.models import SourceLocation


class DecoratorExtraction(BaseModel):
    """Decorator metadata."""

    name: str
    qualified_name: str
    location: SourceLocation | None = None


class ParameterExtraction(BaseModel):
    """Parameter metadata."""

    name: str
    qualified_name: str
    annotation: str | None = None
    default: str | None = None
    location: SourceLocation | None = None


class ImportExtraction(BaseModel):
    """Import metadata."""

    name: str
    module: str | None = None
    alias: str | None = None
    qualified_name: str
    location: SourceLocation | None = None


class CallableExtraction(BaseModel):
    """Function or method extraction."""

    kind: Literal["function", "method"]
    name: str
    qualified_name: str
    location: SourceLocation | None = None
    docstring: str | None = None
    parameters: list[ParameterExtraction] = Field(default_factory=list)
    decorators: list[DecoratorExtraction] = Field(default_factory=list)
    calls: list[str] = Field(default_factory=list)
    return_annotation: str | None = None
    class_name: str | None = None


class ClassExtraction(BaseModel):
    """Class extraction."""

    name: str
    qualified_name: str
    location: SourceLocation | None = None
    docstring: str | None = None
    bases: list[str] = Field(default_factory=list)
    decorators: list[DecoratorExtraction] = Field(default_factory=list)
    methods: list[CallableExtraction] = Field(default_factory=list)


class ModuleExtraction(BaseModel):
    """Top-level module extraction."""

    module_name: str
    file_path: str
    docstring: str | None = None
    imports: list[ImportExtraction] = Field(default_factory=list)
    classes: list[ClassExtraction] = Field(default_factory=list)
    functions: list[CallableExtraction] = Field(default_factory=list)
    ast_dump: str
