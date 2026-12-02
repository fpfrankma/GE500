"""GE500 research desk: deterministic discovery of defensible market stories.

Hard rule for this package: every published figure is computed here, in code,
from the database. A language model may later title, explain or draft prose
around these findings, but it must never originate a number and never decide
whether a finding is true. The Story objects produced here carry their own
evidence so any claim can be recomputed and checked.
"""

from ge500.research.model import Story, StoryScore  # noqa: F401
