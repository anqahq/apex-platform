# IT Helpdesk pack

A first-line IT helpdesk assistant for **Northwind Logistics GmbH**, a fictional company. All content in this
pack is invented sample data; use it as a starting point and replace the documents with your own.

## What is inside
- `apex.yaml`: the agent (instructions, temperature), the judge rubric and one suite of 15 test cases
  (password and account access, VPN, lost devices, software requests, phishing and escalation, plus
  out-of-scope, ambiguous and multi-turn questions).
- `knowledge/northwind-it/`: five documents (IT-101 to IT-501).

## Behaviour under test
The agent answers only from the documents and cites them, says plainly that it cannot open tickets or reset
passwords, never asks for secrets, and treats security incidents as P1 (emergency number first).

## Model
No model is set: the pack uses your organization's default model.

## Adapt it
Replace the files in `knowledge/northwind-it/` with your IT policies, update the cases and their references
to match, then run the suite before and after each change.
