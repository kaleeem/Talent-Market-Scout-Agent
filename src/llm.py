import os
from dotenv import load_dotenv
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_google_genai import ChatGoogleGenerativeAI

load_dotenv()
limiter = InMemoryRateLimiter(requests_per_second=0.2, max_bucket_size=1)
llm = ChatGoogleGenerativeAI(
   model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
   max_retries=2,
   rate_limiter=limiter,
)
