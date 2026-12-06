"""The model-facing layer: prompt, tool contract and the OpenAI client.

Nothing outside this package imports the OpenAI SDK. ``services/planner.py`` is the
only caller of :class:`app.llm.client.OpenAIResponsesClient`, and it receives the
client through its constructor so tests can substitute a fake.
"""
