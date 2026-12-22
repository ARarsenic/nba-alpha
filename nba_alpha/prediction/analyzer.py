import json
from dataclasses import dataclass

from .llm import LLMConfig, complete_json
from .prompts import BLIND_PROMPT


def basketball_input(game, report):
    fields = (
        "injuries",
        "lineups",
        "records",
        "four_factors",
        "shooting_frequency",
        "shooting_accuracy",
        "halfcourt_putbacks",
        "transition",
    )
    return {
        "home": game.home,
        "away": game.away,
        "start": game.start.isoformat(),
        "reports": {key: report[key] for key in fields if key in report},
    }


@dataclass(frozen=True)
class Analyzer:
    config: LLMConfig

    @property
    def model(self):
        return self.config.model

    @classmethod
    def configured(cls):
        return cls(LLMConfig.from_env())

    def predict(self, http, game, report):
        payload = basketball_input(game, report)
        return complete_json(
            http,
            self.config,
            [
                {"role": "system", "content": BLIND_PROMPT},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
        )
