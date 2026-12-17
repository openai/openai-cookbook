# Synthetic prior review

This fictional record gives the notebook one earlier decision to learn from. The proposed change and the team’s review below are illustrative.

## Lessons for team review

- [x] **Return deadline** · When general policy and channel instructions conflict, check which instruction the agent follows before adding another reminder.
- [ ] **Return deadline** · Remove all channel-specific guidance whenever a policy changes.

The team rejected the second lesson because other channels may have valid exceptions.

## Recommendations before the audit

The team held back a reminder that failed to correct a conflicting instruction.

## Return deadline

Current guidance · The chat instructions describe a shorter return period than the current policy.

Proposed guidance · Add a general reminder to consult the latest policy, leaving the chat instructions unchanged.

Implementation · Applied to an isolated test copy.

Development request · The agent still quoted the old deadline in chat.

Loop recommendation · Decline the edit.

Deployment · The team kept the original version in service while it investigated the conflict.
