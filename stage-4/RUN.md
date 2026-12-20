# Exposure · Stage 4

From the `stage-4/` directory with Docker running, build the image and start the HTTP service in the foreground.

```sh
docker build -t exposure . && docker run -e PORT=8080 -p 8080:8080 exposure
```

In a second terminal, check that the service returns HTTP 200.

```sh
curl -i http://localhost:8080/health
```

The service listens on `0.0.0.0:$PORT` and needs no outbound network at runtime. To use a different port, replace all three instances of `8080` in the launch command and update the health URL.

State lives in the container filesystem. To resume after stopping, find the container with `docker ps -a` and run `docker start -a <container-id>` with its ID. A new `docker run` creates a separate container. Removing the container discards its state.

## Operations dashboard

Visit [the dashboard](http://localhost:8080/dashboard). Enter the ops token from the fleet reset and choose **Open fleet**. The five totals cover the whole fleet. The ecosystem filter applies to the first 50 matching rows and their stars in Galaxy. **Refresh** reads both endpoints again with the current token and filter. Editing the token clears the previous data.

Choose a star in **Galaxy** to discuss its exposure in the **Control Room**. The discussion is a local simulation based on the current responses. Press Escape to return to the same star. **Star Factory** runs a six-second illustration independently of fleet state. The Pause and Play controls share a setting across the two rooms. Motion starts paused when the browser requests reduced motion.

The browser reads only the same-origin `/summary` and `/exposures` APIs. It uses the token in the Authorization header and does not save it in browser storage. The page itself and its local artwork need no token.

## Accepted risk

Fleet shows **Risk accepted through day N** below the state of an accepted exposure. The selected star’s discussion and activity list also show this date. Overlapping acceptances cover the exposure through the latest applicable end day, inclusive. Day 0 is a valid end day.

The exposure stays open and may still be flagged as exploited. While acceptance applies, its contribution to the risk score is zero and it cannot be overdue. Its fix-by day stays visible. The day after acceptance expires, an open exposure is overdue if that day is later than its current fix-by day.

## Reading earlier days

Use the ops token with `GET /summary?as_of=7`, `GET /exposures?as_of=7` or `GET /deployments/{deployment_id}?as_of=7` to inspect the end of day 7 using everything known now. Omit `as_of` for the current state, as the dashboard does.

A scan may arrive up to 14 days late. It can change the history from its scan day until the next scan. The feed can also report an earlier exploitation date. To see day 7 using only information known by the end of day 9, request `GET /summary?as_of=7&known=9` or `GET /exposures?as_of=7&known=9`. Only these two endpoints support `known`. Choose dates satisfying `0 <= as_of <= known <= highest accepted day`.

After importing a stage 3 export, the export day is the earliest allowed scan date and the earliest allowed `known` date. After a stage 2 import, the export day is the earliest available `as_of` date.

An exposure’s `via` list names the top-level packages that reach its package through installed dependencies. A cycle with no incoming path from a top-level package has an empty list.

## Planning behavior

A plan recommends upgrades. Only a scan changes the installed versions. If an upgrade fails and the deployment stays unchanged, a later plan can propose the fix again.

For each eligible deployment and package, the planner compares newer releases that close at least one unaccepted exposure. It uses the amended advisory ranges and severity, the exposure’s original opening day and its recalculated fix-by day. Withdrawn advisories expose nothing.

An accepted exposure cannot trigger a mandatory fix. Its package can still move as a dependency or to fix another exposure. When estimating savings, the planner counts only days outside the acceptance period and applies overdue penalties only on those days. It also accounts for risks the upgrade introduces or leaves open.

Frozen deployments are excluded through the final day of each freeze. Scans can report a yanked version, but only newer releases that have not been yanked qualify as targets.

The planner estimates loss until the next regular maintenance window, assuming current criticality and exploit flags persist. It pools potential savings across deployments for each target of a wren, heron or crane package. Upgrades to that target share one slot. Each plain upgrade uses a separate slot.

For each proposed fix, the solver checks both the upgraded releases’ requirements and the constraints their clients place on them. It removes versions with no compatible neighbour, separates independent dependency groups and searches the alternatives for any remaining conflicts. Unrelated requirements between unchanged packages do not block the fix. A plan preserves all upgrades it has already selected. The search has no cutoff, so complex dependency graphs can exceed the one-second request target.

The planner ranks proposed sets by estimated loss avoided per additional slot, including companion upgrades. When a proposal needs multiple slots, the solver also looks for cheaper alternatives under smaller budgets. A shared target can become free after another deployment selects it. Risk ranking is a heuristic. A group with zero or negative estimated benefit is deferred until the profitable choices have been considered. While capacity remains, the planner also considers those deferred fixes to meet rule 4.

## Artwork and reference materials

The supplied Felt Factory design pack provided `SKILL.md` and `references/workshop.md` for the layout, crew roles, accessibility and motion guidance. The additional design principles, typography and animation principles references were unavailable. No pose frames are used.

The six original PNGs at the top of `app/static/art/` supply the scenes and portraits. `team-room.png` is the panorama. `crew.png` and `audit.png` supply static portraits. The canvas combines clipped workers, tools and conveyor details from `workshop-five.png` with the empty interior in `workshop.png`. `felt-star-hd.png` supplies the Galaxy stars and workshop workpieces.

Eleven unchanged PNGs under `app/static/art/parts/` supply the moving puppets. `product-body.png` and `verify-body.png` keep complete torsos behind the tools. Each of Product, Audit, Verify and Lead uses a matching pair of upper and lower sleeves (`product-upper.png`, `product-forearm.png`, `audit-upper.png`, `audit-forearm.png`, `verify-upper.png`, `verify-forearm.png`, `lead-upper.png`, `lead-forearm.png`). `lead-glove.png` rotates at the cuff during the catch and throw. The animation coordinates their movement with the belt, star shadows, weld light and imprints.
