# Prompts

Every LLM prompt lives here as a Jinja template, never as a string in Python code.

```text
prompts/
  closet/            digital closet (garment photo analysis)
    garment_analysis.jinja
  outfits/           outfit recommendations (request parser, stylist)
    parse_request.jinja
    stylist.jinja
  router/            Phase 3 router: which flow handles a chat message
    route.jinja
  system/            shared system prompts / guardrails
```

Rules:

- One prompt per file, named after what it does: `<feature>/<task>.jinja`.
- Load with `helper.llm.prompts.render_prompt("closet/garment_analysis.jinja", **vars)`.
  With `call_llm`, pass the same relative path as `prompt_or_template` / `system_prompt`.
- Pass lists such as categories or colours in from `data/taxonomy.py` instead of
  typing them into the template, so prompts and validation never drift apart.
- A variable that isn't passed raises an error (StrictUndefined); that is intentional.
