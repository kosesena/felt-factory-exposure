# Exposure · Stage 2

From the `stage-2/` directory with Docker running, build the image and start the HTTP service in the foreground.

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

## Planning behavior

A plan recommends upgrades. Only a scan changes the installed versions. For each eligible deployment and package, the planner compares newer releases that close at least one open exposure. It counts the risk of advisories each release would introduce or leave open, including overdue penalties on continuing exposures.

Frozen deployments are excluded through the final day of each freeze. Scans can report a yanked version, but only newer releases that have not been yanked qualify as targets.

Each installation nominates its best fixing target, favoring newer releases on a tie. The estimate covers today through the day before the next regular maintenance window, assuming current criticality and exploit flags persist. Upgrades to the same target of the same wren, heron or crane package share one slot. Each plain upgrade uses a separate slot. The planner ranks slots by total estimated loss avoided. If slots remain, even a fix with zero or negative net benefit qualifies under rule 4.

## Artwork and reference materials

The supplied Felt Factory design pack provided `SKILL.md` and `references/workshop.md` for the layout, crew roles, accessibility and motion guidance. The additional design principles, typography and animation principles references were unavailable. No pose frames are used.

The six original PNGs at the top of `app/static/art/` supply the scenes and portraits. `team-room.png` is the panorama. `crew.png` and `audit.png` supply static portraits. The canvas combines clipped workers, tools and conveyor details from `workshop-five.png` with the empty interior in `workshop.png`. `felt-star-hd.png` supplies the Galaxy stars and workshop workpieces.

Eleven unchanged PNGs under `app/static/art/parts/` supply the moving puppets. `product-body.png` and `verify-body.png` keep complete torsos behind the tools. Each of Product, Audit, Verify and Lead uses a matching pair of upper and lower sleeves (`product-upper.png`, `product-forearm.png`, `audit-upper.png`, `audit-forearm.png`, `verify-upper.png`, `verify-forearm.png`, `lead-upper.png`, `lead-forearm.png`). `lead-glove.png` rotates at the cuff during the catch and throw. The animation coordinates their movement with the belt, star shadows, weld light and imprints.
