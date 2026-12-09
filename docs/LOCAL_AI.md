# Ask Piggy (optional local AI)

The **Ask Piggy** tab answers questions such as "How much did I spend on food last month?" or
"Compare last month with the month before". Example questions are shown until you ask your first one.
It is optional; everything else works without it.

## How it works

- The model runs on your computer in [Ollama](https://ollama.com). The app only calls `127.0.0.1:11434`.
- The model does not do arithmetic. It reads your question, picks a read-only lookup (spending, income,
  transactions, compare two periods, investments, net worth, balances), and explains the numbers the app
  returns. Each answer lists the lookups it used; an answer with no lookup should not be trusted for numbers.
- Models ending in `-cloud` are refused (they run on Ollama's servers).
- Questions and answers are kept only in the open page and are gone when you close it.

## Set up

1. Install Ollama and start it.
2. Download a small model that supports tool calling, for example the default in
   `ledger/llm.py` (`DEFAULT_MODEL`):

   ```
   ollama pull gemma4:e4b
   ```

3. Open the **Ask Piggy** tab and pick the model in the list (the choice is saved in Settings).

Smaller models answer faster and are enough for these lookups; a larger one writes better sentences.
The first answer after starting takes longer while the model loads.

## Change what it can look up

The lookups are `TOOLS` in `ledger/llm.py` (their descriptions) and `llm_tool()` in `ledger/app.py`
(what they return). Keep them read-only.
