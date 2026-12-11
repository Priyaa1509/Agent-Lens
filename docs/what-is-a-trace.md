# What is an agent trace?

An **agent** is a program where an AI model decides which steps to take and which
tools to call to finish a task. A **trace** is the record of one run, a bit like a
flight recorder. It is a list of **events**:

| Event type | Example |
|---|---|
| `user_input` | The user's request |
| `model_call` | The model thinking or planning ("I should look up the order") |
| `tool_call` | The agent asks a tool to act: `lookup_order(order_id=4512)` |
| `tool_result` | What the tool returned, or that it failed |
| `retrieval` | Text pulled from documents or the web |
| `handoff` | Work passed to another agent or a human |
| `error`, `retry` | Something went wrong, or is being tried again |
| `final` | The agent's final answer |

AgentLens reads such a trace after the run and answers four questions:

1. **What happened?** It shows the timeline.
2. **How well did it work?** Did tool calls get results, were there loops, was the policy followed?
3. **Why might it have failed?** It finds the earliest failure, with later ones shown as context.
4. **Was there a security concern?** It looks for suspicious untrusted text, forbidden tools, and leaked secrets.

Each answer is labelled as either an **observation** (directly in the trace) or a
**hypothesis** (an interpretation), and it cites the events it relies on.

Run `agentlens demo` to see a complete example.
