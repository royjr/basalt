"""/research: a question worked as a research task. The user's message is kept as they wrote it (marked research=True);
the model gets it wrapped in the brief below, and the turn thinks at high effort (agent._extra)."""

BRIEF = """[Research mode: the user asked for this to be researched, not answered from memory]
Question: {q}

Work it like this:
1. Plan: split the question into 3-6 sub-questions that together answer it, and put them on your to-do list (TodoWrite)
   so the user sees where you're going.
2. Fan out: give each sub-question to its own subagent (Agent, subagent_type "explore"), all in ONE reply so they run
   at the same time. Brief each fully (it knows nothing of this chat): its sub-question, to search the web
   (WebSearch) and then READ the best pages themselves (WebFetch), not just the result snippets, and to return its
   findings as short points, each with the page's address it came from, plus what it could not find.
3. Check: compare what came back. Where sources disagree, say so; where something central is missing, follow up once
   (search or read it yourself, or one more subagent). Prefer primary sources (the official page, the paper, the
   record) over summaries of them.
4. Write the report as a Markdown file, research/<short-name>.md under your working folder: a title, a short answer
   first, then the findings by sub-question, then "Open questions", then "Sources" as a numbered list of addresses.
   Every factual claim carries its source's number, like [3]. A claim you have no source for is cut, not guessed.
   Open the file for the user (OpenFile).
5. Reply in the chat with the short answer (a few sentences) and where the report is. Don't paste the report.
Keep to the question; if it is ambiguous, research the likeliest reading and say which you took."""


def wrap(question: str) -> str:
    return BRIEF.format(q=question.strip())
