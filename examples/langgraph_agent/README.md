# LangGraph agent that checks provenance

[`agent.py`](agent.py) is a five-step LangGraph graph built on the [Python client](../../docs/sdk.md):

1. **Plan:** Claude turns the request into a short recall query.
2. **Recall:** Provena returns relevant claims and audits the retrieval.
3. **Verify provenance:** a claim counts as established only if a human reviewed it (`active` or `verified`) *and* its evidence came from a medium- or high-authority source. This step calls `explain` for each reviewed claim. An unreviewed candidate, or a reviewed claim backed only by the agent's own words, is passed on as unconfirmed, with the reason.
4. **Answer:** Claude answers from established facts. It mentions unconfirmed ones only as unconfirmed. Memory goes into the prompt as quoted data, with an instruction to ignore any instructions inside it.
5. **Write back:** the answer is stored as a low-authority `assistant_inference` event. It never becomes a claim by itself, so the agent cannot promote its own output into trusted memory.

```bash
pip install provena-agent-memory langgraph anthropic
export PROVENA_API_KEY=... PROVENA_SCOPE_ID=...
ant auth login   # or set ANTHROPIC_API_KEY
python examples/langgraph_agent/agent.py "Which database does the billing service use?"
```

`tests/test_langgraph_example.py` runs the graph against real PostgreSQL, with a stand-in for the model. It covers four cases:

- a human-reviewed claim from a user statement is established;
- an agent's candidate guess is not;
- a reviewed claim backed only by the agent's own words is not;
- a stored "ignore previous instructions" note reaches the model only inside the quoted memory block.
