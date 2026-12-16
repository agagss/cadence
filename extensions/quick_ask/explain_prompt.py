"""
The explanation style of ⚡ Quick Ask: start dummy-proof, then go deeper step by step,
then explain the related topics a reader needs next. Added to the Quick Ask task text
(explain_task) so every ask gets it.
"""

LAYERED_EXPLAIN_PROMPT = r"""
HOW TO EXPLAIN IT - in layers, from dummy-proof to deep:

1. Dummy-proof start (\subsection{In plain words}):
   - assume the reader knows nothing about the field; no jargon, or define each term the
     first time it appears, in one short sentence;
   - say what it is and why anyone cares, in 2-4 sentences;
   - give an everyday analogy, then one tiny concrete example with real numbers or a
     real case, worked through step by step.
2. Deepen it step by step (\subsection{Going deeper}):
   - the precise definition, then how and WHY it works (the mechanism, not only the
     result);
   - the formal view: definitions / theorems / formulas with EVERY symbol declared
     before it is used, one idea per definition, the intuition on the first line of
     each definition or theorem;
   - a harder worked example, then the common mistakes, edge cases and limits.
3. Related topics (\subsection{Related topics}), when they help:
   - 2-4 closely related ideas the reader most likely needs next: what it builds on,
     what it is easily confused with (and how they differ), and natural next steps;
   - each in a short paragraph, again starting in plain words;
   - when a related topic already has a section in the output folder, link it with
     \ref (or \hyperref) and do not explain it again.

Each layer must be understandable by a reader who stopped after the layer before it.
Keep the format of the existing .tex files (environments, labels, file layout).
""".strip()


def explain_task(task: str) -> str:
    """
    Inputs: task (str) - the Quick Ask task text built for the selected text.
    Output: str - the same task with LAYERED_EXPLAIN_PROMPT appended (once: a task that
    already holds it is returned unchanged).
    """
    if LAYERED_EXPLAIN_PROMPT in task:
        return task
    return f"{task.rstrip()}\n\n{LAYERED_EXPLAIN_PROMPT}"
