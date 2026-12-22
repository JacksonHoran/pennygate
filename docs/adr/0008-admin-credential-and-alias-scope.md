# 0008. Static admin token and per-team model aliases

- Status: Accepted
- Date: 2026-12-21

## Context
Two parts of roadmap question Q1 block M1: what credential protects the admin
API, and whether model aliases (ADR 0007) belong to a key or to a team.
Admin-flagged virtual keys would need a separate way to create the first one.
Per-key aliases would turn one provider switch into a change on every key.

## Decision
- **Admin credential:** one static secret, `PENNYGATE_ADMIN_TOKEN`, sent as
  `Authorization: Bearer <token>` and compared in constant time. A token
  shorter than 32 characters stops the app from starting. With no token set,
  the app starts and every admin route returns `401`.
- **Alias scope:** per team. All keys with the same `team_id` share one set of
  aliases, unique on `(team_id, alias)`.
- An alias must point to a registered model, never to another alias. It cannot
  be saved under a registered model's name, which would silently redirect
  requests for that model.

## Consequences
- Admins share one secret, so actions cannot be traced to a person, and
  changing the secret needs a restart. A later ADR can replace it.
- One change switches a model for every app in the team, and a replacement key
  gets the team's aliases automatically. A wrong change also affects every app
  in the team that uses the alias.
- Two apps in a team cannot use one alias for different models. They need two
  aliases, which is also how to try a new model on one app first.
- A key's allowed models still apply, because they are checked against the
  resolved model.
