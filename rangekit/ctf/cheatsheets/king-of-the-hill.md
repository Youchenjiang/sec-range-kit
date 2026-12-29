# King of the Hill (bots, ladders, repeated rounds)

You submit a program, configuration or line-up; it plays every round and the ranking gives points.
The score depends on the other teams and on rules that may change, so the work never "finishes": budget it.

## Before writing anything

1. **Who scores?** Read how rank turns into points. If only the top N get any, find out what rank N looks like now.
   A better version that still ends below N earns nothing.
2. **What multiplies the score?** List difficulty levels, multipliers and bonuses. Compare points per hour of work
   across them, not only the level you can already clear.
3. **What limits you?** Uploads per hour, cooldown, one active entry, when a new entry takes effect.
4. **What is public?** Replays, other teams' entries, match logs, the engine source. Save them from round one if the
   rules allow it; old rounds may disappear.
5. Set a time budget and one owner. Compare it with the unsolved challenges at every check below.

## First hours

- Submit a simple valid entry early, so that rounds count while you build a better one.
- Get the engine running locally and replay one official match. Trust local results only once the outcome matches.
  Use that one real result to calibrate how the scorer counts things (moves, placements, restarts); your own script's
  counters are not the server's.
- Build a small test set from real opponents, including the ones you lose to. Beating your own old versions proves little.
  Include entries ranked near you: against the top ones alone every version may lose and look the same.
- Keep the newest batch of opponents out of tuning and use it only to judge. In one contest a tuned bot led the old one
  85% to 74% on the opponents it was tuned on, then trailed it 63% to 70% on the next batch. More seeds do not show this.
  Once you tune on a batch, wait for a newer one to judge with.

## Randomness

- Find out where each round's seed or map comes from: fixed, published, derived from a round number, or secret.
- If the rules let you know it in advance, work that is expensive during a match can be done before it.
- If it is secret, test over many seeds. One good run is not a result.
- Do not attack the platform to learn a seed.

## When the rules or the engine change

Assume the old entry is outdated until it is measured again. Do this before tuning anything:

1. Diff the new engine or rules against the old copy; write down what each change makes stronger or weaker.
2. Rerun the current entry against the test set on the new version.
3. Look at what the top teams submit in the first rounds after the change.
4. Decide: keep, patch or rewrite. Write down the decision and the time.

If changes are announced in advance, do not spend hours on small parameter gains for the current version.

## Nights

Rules may change at night with little notice. Before the first night, name who can be woken and a backup.
For head-to-head bot games, `tools\koh-night\` watches the sources, lets an AI adapt the bot and wakes a
person only when that fails. Test the PC alarm before relying on it.

## Regular check (every few hours, and after each change)

| Question | Why |
|---|---|
| Rank over time | Platforms often pair equals: win rate stays near half while the rank falls |
| Win rate per entry and per rule version | One overall number hides a drop after a change |
| Which teams beat us most, and with what | Shows the next opponent to add to the test set |
| What do the top entries do that ours does not | A different method beats more tuning of the same one |
| Distance to the lowest rank that scores | Tells you whether to go on or stop |

Tuned the same idea 3 times without moving up? Stop tuning; study a top entry or move to another challenge.

## Sweeping parameters

`templates/sweep.py` runs a grid against a local copy, resumes after a stop and flags wins.

- A run that lasts longer is not progress by itself: check the quantity that decides the result (damage, boss HP,
  distance). Often the opponent only advanced more slowly.
- Many sweeps and no win means the structure is wrong (roster, role, algorithm). Change that, not the timings.

## Records

- Keep source, built file, SHA-256, rule version, upload time and results for every entry you field.
- Keep the last good entry ready to go back to.
- Log matches without gaps; missing rounds cannot always be fetched later.
- A person uploads or activates entries, unless the rules and the team allow automation.
