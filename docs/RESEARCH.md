# Research sources and limitations

- **Sources:** each company's official website.
  - `robots.txt` is fetched first; disallowed paths are skipped and listed in the report.
  - `sitemap.xml` is used to find pricing, feature, product, about and customer pages; well-known paths are tried
    when there is no sitemap.
  - Requests use an identifying User-Agent and are limited to 1 page request per second overall, up to 6 pages per company.
- **Only public addresses:** websites pointing at internal names, private or loopback IPs, or non-standard ports
  are rejected (SSRF guard).
- **Not used:** logins, paywalls, scraping review sites or LinkedIn, headless browsers, search engine scraping.
- **Limitations:**
  - Pages rendered only by JavaScript give little text and are recorded as skipped.
  - Many companies hide pricing ("contact sales"), so pricing is shown as *Not publicly available*.
  - The content is self-reported by each company and reflects the moment it was fetched.
  - A search or news API (for example Tavily) would add third-party coverage; it is not required and not included.
- **LLM:**
  - Claude (`claude-opus-5-5`, schema-constrained output) is the quality option.
  - GPT (`gpt-5.4-mini`) and Gemini (`gemini-3.5-flash`) use the same interface over plain HTTP with JSON-schema
    output. The demo runs used Gemini.
  - Ollama `qwen2.5:7b` is free and offline, but slower and less nuanced.
  - Every factual claim must cite fetched sources, and prices must appear in the cited text. This is checked in
    code, and anything unsupported is removed.
