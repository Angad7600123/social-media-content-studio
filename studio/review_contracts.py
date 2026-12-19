"""Shared contracts for narrative decisions and visual observations.

These records describe review data. They do not invoke a model or mutate a story.
"""
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class VisualObservation(BaseModel):
    asset_id: str = Field(min_length=1, max_length=128)
    asset_version: str = Field(min_length=1, max_length=128)
    shot_id: str = Field(min_length=1, max_length=128)
    timestamp_seconds: float = Field(ge=0, allow_inf_nan=False)
    observed: str = Field(min_length=1, max_length=3000)
    expected: str = Field(min_length=1, max_length=3000)
    mismatch: str = Field(default='', max_length=3000)
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    severity: Literal['none', 'minor', 'blocking', 'uncertain']


class NarrativeProposal(BaseModel):
    story_revision: str = Field(min_length=1, max_length=128)
    observation_ids: list[str] = Field(min_length=1, max_length=100)
    action: Literal['accept', 'revise', 'regenerate', 'user_review']
    affected_beat_ids: list[str] = Field(default_factory=list, max_length=100)
    affected_shot_ids: list[str] = Field(default_factory=list, max_length=100)
    affected_line_ids: list[str] = Field(default_factory=list, max_length=100)
    changes_plot: bool = False
    changes_locked_script: bool = False
    rationale: str = Field(min_length=1, max_length=5000)

    @model_validator(mode='after')
    def require_scoped_changes(self):
        if self.action in ('revise', 'regenerate') and not (
            self.affected_beat_ids or self.affected_shot_ids or self.affected_line_ids
        ):
            raise ValueError('A change proposal must identify its affected items')
        return self

    @property
    def requires_user_approval(self):
        return self.changes_plot or self.changes_locked_script or self.action == 'user_review'
