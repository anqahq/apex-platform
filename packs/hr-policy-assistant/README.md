# HR policy assistant

A ready-made agent that answers employee questions from a company's HR policies, cites the document it
used, and sends people to HR when the policies do not cover the question.

The company is **Brightfield Collaborative**, a fictional consultancy. All documents and the sample
questions are invented for demos; replace them with your own policies.

## What is in the pack

- `apex.yaml`: the agent (answer only from the documents, cite, admit gaps), a judge rubric
  (groundedness, citation, admits_gaps, tone) and one suite with 15 cases. The cases include questions the
  documents do not cover, ambiguous questions and a multi-turn conversation.
- `knowledge/brightfield-policies/`: six documents (time off and leave, code of conduct, remote work and
  IT, benefits, expenses and travel, onboarding and performance).

## Use it

Install the pack from the portal or with `apex pack install packs/hr-policy-assistant`, then run the
"HR policy questions" suite. To make it yours, replace the files in `knowledge/brightfield-policies/`,
then adjust the instructions and cases.
