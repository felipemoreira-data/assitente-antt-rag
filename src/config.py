import re
from dataclasses import dataclass, field

from google import genai
from supabase import create_client


@dataclass(frozen=True)
class Settings:
    url: str
    public_key: str = field(repr=False)
    gemini_key: str = field(repr=False)

    @classmethod
    def read(cls, env):
        names = ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "GEMINI_API_KEY")
        values = [env.get(name, "").strip() for name in names]
        for name, value in zip(names, values):
            if not value:
                raise ValueError(f"Configure {name}")
        url, public, gemini = values
        if not re.fullmatch(r"https://[a-z0-9-]+\.supabase\.co/?", url):
            raise ValueError("Confira SUPABASE_URL")
        if not public.startswith("sb_publishable_"):
            raise ValueError("Use uma SUPABASE_PUBLISHABLE_KEY")
        return cls(url.rstrip("/"), public, gemini)

    def database(self):
        return create_client(self.url, self.public_key)

    def ai(self):
        return genai.Client(api_key=self.gemini_key, vertexai=False,
                            http_options={"timeout": 15000})
