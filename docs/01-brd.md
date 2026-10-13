# Business Requirements: Vietnamese Online Trend Detection and Analysis System

> Status: Approved
> Updated: 2026-10-13
> Author: Quách Gia Kiệt
> Document ID: BRD-TREND-001

## 1. Problem and Desired Outcome

### Problem

Researchers, marketers, and small businesses need to track emerging topics across Vietnamese public media. They face three problems:

- Relevant content is scattered across sources.
- Keyword searches miss unexpected events; slang and informal language make manual analysis difficult.
- Commercial social listening products offer broad capabilities, but licensing costs and closed operating models do not suit every organization that needs control over its data.

### Desired outcome

Build an open-source, self-hosted system that:

- Collects selected public content and discovers topics without a keyword list.
- Ranks developments and provides summaries, sentiment, and risk assessments.
- Lets operators manage their own AI service keys.

The objectives below are targets to verify, not achieved results:

- **BO-01:** No mandatory recurring platform license fee. The deploying organization still pays for infrastructure and AI services.
- **BO-02:** Detect emerging trends within 30–60 minutes after discussion grows sharply across monitored sources.
- **BO-03:** Reduce manual reading and synthesis time by 80% through cluster-level analysis.
- **BO-04:** Avoid splitting the same event into separate trend profiles across consecutive processing windows in the evaluation dataset.

## 2. Primary Users

Marketers need early notice of fast-growing topics. Analysts need to inspect content, compare sources, and follow an event over several days. Operators need to deploy the system and manage data sources and AI service costs. These distinct needs define the journeys below.

## 3. Scope

### In scope

- Periodically collect public content from selected Threads accounts, TikTok creators, YouTube channels, and RSS feeds; clean Vietnamese text, normalize informal writing, and remove noise.
- Group related content by meaning without user-supplied keywords or a fixed cluster count; rank trends by discussion growth, recency, engagement, and spread across sources.
- Produce a title, brief summary, sentiment distribution, risk level, and suggested actions from representative content in each cluster.
- Merge observations of the same event across processing windows; provide rankings, filters, source distribution, and trend details with a timeline.
- Support self-hosting and AI service keys supplied by the operator.

### Out of scope

- Private groups, private accounts, or sources that require bypassing access controls; automated posting, commenting, or platform manipulation.
- In-depth image or audio analysis and languages other than Vietnamese. The system uses available text, source-provided transcripts, and engagement metrics.

## 4. Core User Stories

### US-01: Discover trends across sources — Now, P1

As a marketer, I want a ranked view of topics from multiple sources so I can spot growing discussions without opening each platform.

Acceptance criteria:

- After source data is processed, the overview lists trends by descending score with their titles and contributing sources.
- Selecting a source updates the list within one second to show only trends containing data from that source. If none match, the view says so rather than showing stale results.

Related: BR-01, BR-02, BR-03, BU-R-01.

### US-02: Identify emerging trends — Now, P1

As a marketer, I want to see topics accelerating early so I can assess opportunities or risks in time.

Acceptance criteria:

- When discussion grows quickly over the past 1–2 hours, the system marks the trend as Emerging and lets users filter by that state.
- A cluster that has not met the trend qualification rule is not shown as an emerging trend.

Related: BR-03, BU-R-01, BU-R-02.

### US-03: Review summaries and risk — Now, P1

As an analyst, I want a trend summary, sentiment distribution, and risk level so I can assess it without reading every source item.

Acceptance criteria:

- Opening an analyzed trend shows up to three summary points, sentiment distribution, risk level, and suggested actions.
- A negative sentiment share above 40%, or a critical safety signal, produces a High risk level. If analysis is unavailable, the view reports missing data rather than implying a conclusion.

Related: BR-04, BU-R-03.

### US-04: Track one event across processing windows — Now, P2

As an analyst, I want observations of the same event kept in one profile so I can follow its multi-day history without duplicate trends.

Acceptance criteria:

- When a new cluster matches an active trend under BU-R-04, its items retain the stable trend identity and update the aggregates and history without creating a duplicate profile.
- The detail view shows a timeline for recorded processing points and clearly reports when no history exists.

Related: BR-05, BU-R-02, BU-R-04.

## 5. Additional Business Requirements

Existing BR IDs remain stable because the SRS, API, and data design refer to them. These requirements describe cross-cutting or operational conditions rather than repeating user interactions.

| ID | Requirement | Acceptance condition |
| :--- | :--- | :--- |
| BR-01 | Collect periodically from at least three independent digital platforms or sources; one source failure must not stop the others. | Working sources continue supplying data while another source is unavailable. |
| BR-02 | Topic discovery must not depend on a user-defined keyword list. | The system finds a new topic in monitored data without configured keywords. |
| BR-03 | Trend ranking considers discussion growth and recency. | Rankings reflect changes between observation windows. |
| BR-04 | Analyze representative cluster content to control AI processing volume. | The system produces cluster-level analysis without sending each item separately to the AI service. |
| BR-05 | Match new clusters against active trends across processing windows. | Matching content joins the existing profile and continues its history. |
| BR-06 | Support self-hosting and operator-supplied AI keys without mandatory platform licensing. | The system runs using infrastructure and valid keys controlled by the operator. |

## 6. Rules, Constraints, and Assumptions

- **BU-R-01 — Trend qualification:** A cluster has at least three items, meets its configured engagement threshold, and is not classified as spam, advertising, or noise.
- **BU-R-02 — Lifecycle:**
  - Emerging: rapid growth with low cumulative volume.
  - Spiking: a sharp rise across sources.
  - Peaked: growth has plateaued.
  - Decaying: no new items over consecutive windows.
  - Archived: the inactivity threshold has passed, but the profile remains available for historical queries.
- **BU-R-03 — Risk levels:** Low for negative sentiment below 15%; Medium from 15% through 40%; High above 40% or when a critical safety signal is present.
- **BU-R-04 — Event merging:** Compare a new cluster with trends active during the previous 48 hours. At composite similarity of at least 0.75, attach its items to the existing trend and update its aggregates instead of creating a new profile.
- Collect only public content and respect each source's access restrictions and service limits. Do not collect sensitive personal data or private messages.
- Assume selected sources continue publishing and the operator supplies adequate infrastructure and valid AI service credentials.
