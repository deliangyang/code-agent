import logging
from abc import ABC, abstractmethod

from config import Config

logger = logging.getLogger(__name__)


class BaseAgent(ABC):
    def __init__(self, config: Config, system_prompt: str):
        self.config = config
        self.system_prompt = system_prompt

    @abstractmethod
    def run(self, *args, **kwargs) -> dict:
        raise NotImplementedError

    @property
    def name(self) -> str:
        return self.__class__.__name__
