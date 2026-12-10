# Chennai flood relief control room

Draw a flood on the map and watch relief trucks find another way.

Five agents keep eight shelters supplied from four depots. When a flood closes
roads they reroute trucks, find other suppliers, and ask a person before doing
anything drastic.

## Run it

You need [Python 3.12](https://www.python.org/downloads/) or later and
[Node.js 22.13](https://nodejs.org/) or later. Open a terminal in the project folder.

### Windows

First time only:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
```

Every time:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --port 8000
```

### Mac or Linux

First time only:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
```

Every time:

```bash
.venv/bin/python -m uvicorn app.main:app --app-dir backend --port 8000
```

Then open http://localhost:8000. Only live weather and reading SOS messages need
the internet. The cyclone replay does not.

### Sign in to Claude

The SOS inbox uses Claude (`claude-opus-5-5`). Before starting the server, do
one of these in the same PowerShell window:

- `ant auth login`, if you have Anthropic's `ant` command-line tool. It opens the
  browser and there is no key to manage.
- `$env:ANTHROPIC_API_KEY = "..."`, with a key from
  https://platform.claude.com/settings/keys. Keep it out of the project files.

Without either, SOS messages still arrive, and a person fills in the details by hand.

While changing the frontend, leave the server running and use
`npm.cmd --prefix frontend run dev` (`npm` on a Mac), then open http://localhost:5173.

## Put it online

`render.yaml` and `Dockerfile` set the app up on [Render](https://render.com), which
has a free plan.

1. Push this project to GitHub.
2. Sign in to Render with GitHub and choose **New > Blueprint**.
3. Pick this repository, then **Apply**. The first build takes several minutes.
4. To let Claude read SOS messages, open the service's **Environment** page and add
   `ANTHROPIC_API_KEY`. Set a spending limit on that key's workspace first.

On the free plan the app goes to sleep after 15 minutes without visitors, and takes
a minute or two to wake. Open the link before you present.

Each browser gets its own simulation, so visitors can't disturb each other. It waits
while nobody is watching, and is forgotten 10 minutes after the last tab closes.

| Setting | What it limits | Default |
|---|---|---|
| `MAX_ROOMS` | Visitors at once | 20, or 8 in `render.yaml` |
| `SOS_DAILY_LIMIT` | Messages Claude reads per day, for all visitors together | 100 |

The daily count starts again if the server restarts, so the spending limit is the
real safeguard.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check backend
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run lint
```

GitHub runs all of these on every push, scans the packages for known
vulnerabilities, and builds and starts the container.

The server tests run on the real road data. One test throws random floods at the map and
checks that no truck ever drives into water and no stock goes missing.

## What is real and what is simulated

| Real | Simulated |
|---|---|
| Chennai main roads, coastline and rivers (OpenStreetMap) | Trucks and their positions |
| Shortest safe path over those roads | Supplier stock and shelter needs |
| Live rain and the rain of Cyclone Michaung, December 2023 (Open-Meteo) | Flood zones, drawn by hand or preset |
| | Outlines of low-lying areas, and how much rain floods them |

Place names are real localities, but the shelters and depots are invented.

## How it is put together

| File | Job |
|---|---|
| `backend/app/roads.py` | Road network, closing flooded roads, route search |
| `backend/app/trucks.py` | Driving, including turning back mid-road |
| `backend/app/agents/` | Sentinel, Needs, Supply, Route and Coordinator, one file each |
| `backend/app/world.py` | Shared state and what the browser sees |
| `backend/app/scenario.py` | Places, stock, people and preset floods |
| `backend/app/main.py` | API and live updates |
| `backend/app/rooms.py` | One simulation per visitor, and the limits on each |
| `backend/app/protection.py` | Browser protections and request limits |
| `frontend/src/ReliefMap.tsx` | Map and flood drawing |
| `frontend/src/App.tsx` | Page layout, with each panel in its own file |
| `backend/app/sos.py` | Reading SOS messages with Claude |
| `backend/app/weather.py` | Live rain and the storm replay |
| `frontend/src/WeatherCard.tsx` | Weather card |
| `backend/app/compare.py` | The storm under three ways of working |
| `frontend/src/Comparison.tsx` | The **Compare plans** window |
| `frontend/src/SosInbox.tsx` | SOS inbox and the form for unclear messages |

## Accessibility

- Everything works from the keyboard. Places can be flooded from a list, so nobody
  has to draw with a mouse.
- **Shelter supplies** gives the map's figures as a table.
- Screen readers hear alerts and questions, not every delivery. Messages are marked
  with their language, so they are read in the right voice.
- After a decision, keyboard focus moves to the next one instead of getting lost.
- Moving things can be paused, and animations respect the reduced motion setting.

The website tests run the axe checker on the busiest screens. Security is covered in
[SECURITY.md](SECURITY.md).

## How weather is used

Sentinel checks the rain at four low-lying areas every ten minutes: the last 18
hours plus the next 6.

1. At 64.5 mm ("heavy rain" in India Meteorological Department terms) an area is
   marked at risk. Its roads stay open, but trucks avoid them where they can.
2. At the area's own limit, Sentinel asks a person whether to close its roads.
3. Closed roads stay closed until a person clears them, even after the rain stops.

**Replay 2023 cyclone** plays the rain of 3 to 5 December 2023, one storm hour
every ten seconds at normal speed. The first closing question comes after about a
minute. The rain figures are weather-model estimates, not rain-gauge readings, and
the rain that really fell next stands in for the forecast.

Weather data by Open-Meteo.com, under CC BY 4.0.

## Do the agents help?

We ran the cyclone's rain 12 times, each starting at a different hour, under three
ways of working.

| | Fixed routes | Drivers find a way | Agents |
|---|---|---|---|
| People who ran out of supplies, of 3,390 | 880 | 0 | 0 |
| Time from order to delivery | 86 min | 56 min | 44 min |
| Storms that stranded a truck | 7 of 12 | 7 of 12 | 1 of 12 |

People and times are the middle result of the 12 runs.

- **Fixed routes:** one route from each depot to each shelter, chosen before the
  storm. When a driver reports water, every planned route through it is dropped.
- **Drivers find a way:** the same plan, but drivers take the best way round once
  water is reported.
- **Agents:** the full team, watching the rain.

Against fixed routes the gain is large. Against drivers who find their own way,
nobody runs out either time. What the agents add is early warning: trucks keep
off low ground before it floods, so fewer are stranded and deliveries are quicker.

The rules are the same for all three:

- Same trucks, stock, shelters and floods. The storm runs at its real speed, for
  38 to 49 hours depending on the start.
- Water covers an area when its rain limit is reached, and stays. That is the same
  moment Sentinel asks to close it, and a person takes 5 minutes to answer.
- A driver who meets water stops at the edge and reports it by radio. A truck
  already inside is stuck, and another is sent.
- Nobody uses boats. An order that never arrives counts as waiting until the end.

The agents' lead depends on quick answers to their questions. At 15 minutes an
answer, 3 of 12 storms stranded a truck and deliveries took 45 minutes. At 30
minutes it was 6 of 12 and 58 minutes, no better than drivers finding their own way.

It is still a simulation with invented shelters and estimated flood limits, so read
it as a comparison, not a forecast. One agent run did strand a truck, and its
deliveries took 71 minutes.

After changing the agents or the scenario, work it out again. It takes a few minutes:

```powershell
.\.venv\Scripts\python.exe backend\scripts\build_comparison.py
```

## Where the AI is, and where it isn't

Claude reads each SOS and fills in a fixed form: where, how many people, what
they need and how urgent it is. It can only pick one of the known shelters, and
leaves blank what the message doesn't say. Anything unclear, or for more than
500 people, waits for a person. Quantities, suppliers and routes are then worked
out by ordinary code, never by a language model. The other agents follow rules.

The automated tests use made-up Claude replies, so they check what happens after
a message is read, not how well Claude reads it.

Map data © OpenStreetMap contributors, available under the Open Database License.
