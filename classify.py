"""Step 2: LLM classification into structured JSON.

Pick a provider with the PROVIDER env var ("deepseek" or "anthropic").
If unset, DeepSeek is used when DEEPSEEK_API_KEY is set, otherwise Anthropic.

  DeepSeek : pip install openai    ; export DEEPSEEK_API_KEY=...   (default model: deepseek-chat)
  Anthropic: pip install anthropic ; export ANTHROPIC_API_KEY=...  (default model: claude-sonnet-5-5)
  Optional : export MODEL=<model id> to override the default model

Run:   python classify.py 20         -> trial run on the first 20 signals
       python classify.py            -> all signals -> predictions.jsonl

Every output row records which provider/model produced it (pred_provider, pred_model).
"""
import os, sys, json

PROVIDER = os.environ.get("PROVIDER") or ("deepseek" if os.environ.get("DEEPSEEK_API_KEY") else "anthropic")
TYPES = {"user_intent", "creator_lead", "partnership_fit", "irrelevant"}
ACTIONS = {"draft_reply", "draft_dm", "shortlist", "ignore"}
SYSTEM = """You help the overseas growth team of an AI creative platform find opportunities in public posts.
Classify the signal and return ONLY a JSON object with keys:
type: one of "user_intent" (wants to make/solve something the product helps with), "creator_lead" (a creator worth supporting/featuring),
      "partnership_fit" (channel/community with distribution potential), "irrelevant"
score: integer 0-100 (priority for the team)
why_this_matters: one sentence
recommended_action: one of "draft_reply", "draft_dm", "shortlist", "ignore"
draft: a short, non-spammy draft message if action is draft_reply or draft_dm, else ""
Context: every signal comes from a THIRD-PARTY YouTube channel (a video, or a comment on it). Our team does not own that channel
and is not the video's creator, so never write as the creator and never answer on the creator's behalf (no "we'll make that video").
Drafts speak as a person from the platform team, stay short, make no promises, and mention the product only if it is clearly relevant.
A comment is "user_intent" only if the person wants to make or solve something our product could help with; thanking the creator,
asking about the creator's own course or program, or requesting more videos from the creator is "irrelevant".
Never claim to be a human. Be conservative: use "irrelevant" when unsure."""

# Both SDKs retry rate-limit (429) and server errors with exponential backoff.
if PROVIDER == "deepseek":
    from openai import OpenAI
    MODEL = os.environ.get("MODEL", "deepseek-chat")
    client = OpenAI(api_key=os.environ["DEEPSEEK_API_KEY"], base_url="https://api.deepseek.com", max_retries=6)

    def complete(payload):
        r = client.chat.completions.create(
            model=MODEL, max_tokens=500, temperature=0, response_format={"type": "json_object"},
            messages=[{"role": "system", "content": SYSTEM},
                      {"role": "user", "content": json.dumps(payload)}])
        return r.choices[0].message.content or ""
elif PROVIDER == "anthropic":
    import anthropic
    MODEL = os.environ.get("MODEL", "claude-sonnet-5-5")
    client = anthropic.Anthropic(max_retries=6)

    def complete(payload):
        msg = client.messages.create(model=MODEL, max_tokens=500, system=SYSTEM,
                                     messages=[{"role": "user", "content": json.dumps(payload)}])
        return msg.content[0].text
else:
    raise SystemExit(f"Unknown PROVIDER {PROVIDER!r}: use 'deepseek' or 'anthropic'")

def call(payload):
    t = complete(payload)
    pred = json.loads(t[t.find("{"): t.rfind("}") + 1])
    if pred.get("type") not in TYPES or pred.get("recommended_action") not in ACTIONS:
        raise ValueError(f"invalid label in model output: {t[:200]}")
    pred["score"] = max(0, min(100, int(pred.get("score", 0))))
    return pred

def classify(sig):
    payload = {k: sig.get(k) for k in ("platform", "kind", "text", "author", "channel_subs")}
    try:
        return call(payload)
    except (ValueError, TypeError):  # malformed JSON / labels: retry once
        return call(payload)

def main(inp="signals.jsonl", out="predictions.jsonl", limit=None):
    n = errors = 0
    print(f"provider={PROVIDER} model={MODEL}")
    with open(inp) as f, open(out, "w") as g:
        for line in f:
            if limit is not None and n >= limit:
                break
            sig = json.loads(line)
            try:
                pred = classify(sig)
            except Exception as e:
                errors += 1
                pred = {"type": "error", "score": 0, "why_this_matters": str(e), "recommended_action": "ignore", "draft": ""}
            pred["provider"], pred["model"] = PROVIDER, MODEL
            g.write(json.dumps({**sig, **{f"pred_{k}": v for k, v in pred.items()}}) + "\n")
            n += 1
            if n % 50 == 0:
                print(f"  {n} classified ({errors} errors)")
    print(f"done -> {out}: {n} signals, {errors} errors")

if __name__ == "__main__":
    main(limit=int(sys.argv[1]) if len(sys.argv) > 1 else None)
