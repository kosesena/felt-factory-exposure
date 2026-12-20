# Exposure · Stage 1

From the `stage-1/` directory with Docker running, build the image and start the HTTP service in the foreground.

```sh
docker build -t exposure . && docker run -e PORT=8080 -p 8080:8080 exposure
```

In a second terminal, check that the service returns HTTP 200.

```sh
curl -i http://localhost:8080/health
```

The service listens on `0.0.0.0:$PORT` and needs no outbound network at runtime. To use a different port, replace all three instances of `8080` in the launch command and update the health URL.

State lives in the container filesystem. To resume after stopping, find the container with `docker ps -a` and run `docker start -a <container-id>` with its ID. A new `docker run` creates a separate container. Removing the container discards its state.

## Planning behavior

A plan recommends upgrades. Only a scan changes the installed versions. For each eligible deployment and package, the planner compares newer releases that close at least one open exposure. It counts the risk of advisories each release would introduce or leave open, including overdue penalties on continuing exposures.

The planner ranks upgrades by the estimated loss avoided from today through the day before the next maintenance window. It assumes current criticality and exploit flags persist over that interval. Equally good targets favor the newest release. Ties between upgrades use deployment ID and then package name in ascending order. If slots remain, even a fix with zero or negative net benefit qualifies under rule 4.
