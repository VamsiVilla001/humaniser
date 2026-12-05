"""The one instruction the adapter is trained with and served with. It contains none of the author's text."""

ENGINE_MODEL = "my-style"      # model name the local engine server answers to

ENGINE_SYSTEM = ("Rewrite the paragraph in the author's own natural writing style. Keep the meaning and every "
                 "fact, number, name and technical term. Do not add or remove information. "
                 "Reply with the rewritten paragraph only.")

# Used to build training pairs: the author's paragraph is the target, this makes the "AI-sounding" input.
AI_STYLE_SYSTEM = ("Rewrite the user's paragraph in the typical voice of an AI writing assistant: formal, polished and "
                   "generic, with long balanced sentences, abstract vocabulary (for example 'facilitates', "
                   "'comprehensive', 'crucial', 'leverages'), hedged and impersonal. Keep every fact, number, name "
                   "and example, and keep roughly the same length. Change only the wording: do not add any claim, "
                   "detail, reason, result or interpretation that the paragraph does not state, and do not leave "
                   "anything out. Reply with the rewritten paragraph only.")
