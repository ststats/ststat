# ststat

StarUniv와 Synergy가 사용하는 중앙 배치 파이프라인입니다. 외부 데이터를 수집하고 계산한 뒤 공유 Supabase에 게시합니다.

## 담당 영역

- EloBoard 로스터 후보와 경기 수집
- H2H, 종족전, 랭킹, 레이팅 스냅샷 계산
- 월 누적치(Poonggo, 변수로 트래키파이)와 Synergy 일별 통계 게시
- YouTube 영상 메타데이터 수집
- 활동 멤버의 숲 다시보기·유튜브(쇼츠 포함) 최근 20개씩 수집(영상 탭 '다시보기'·'유튜브')
- StarUniv 경기·라운드 무결성 감사

수동 편집 필드의 소유자는 StarUniv 관리자입니다. 세부 쓰기 경계는 `config/ownership.yml`에 있습니다.

## 실행

필수 환경변수:

- `SUPABASE_URL`
- `SUPABASE_SERVICE_ROLE_KEY`
- 영상 작업용 `YOUTUBE_API_KEY`

```powershell
python -m pip install -r requirements.txt
python -m pip install -r requirements-dev.txt   # 테스트용(pytest). 운영 파이프라인은 설치하지 않음
python -m pytest -q                             # 코드 모양은 ruff format
npm ci && npm test                              # 방송 상태 수집·Edge Function JS 테스트(코드 모양은 npm run format)
python scripts/run_job.py healthcheck
python scripts/run_job.py sync_roster
python scripts/run_job.py sync_eloboard
python scripts/run_job.py calculate_eloboard_stats
python scripts/run_job.py sync_synergy_daily
python scripts/run_job.py sync_videos
python scripts/run_job.py sync_member_videos
python scripts/run_job.py audit_match_rounds
```

운영에서는 Supabase pg_cron(staruniv `supabase/schedule.sql`의 `ststat-pipeline`)이 매일 03:50·07:50·11:50·15:50·19:50·23:50
(한국 시간, 4시간마다) `workflow_dispatch`로 `.github/workflows/pipeline.yml`(경기·랭킹·방송통계·점검)을 실행합니다.
추천·멤버 영상과 오늘 방송통계는 `.github/workflows/refresh.yml`이 30분마다(매시 13·43분)와 하루 마감 23:57에 따로 갱신합니다(같은 pg_cron).
둘 다 오라클 서버의 self-hosted 러너(라벨 `oracle`)에서 돌고, 파이썬 패키지는 서버에 남겨 두고 다시 씁니다.
서버가 멈추면 저장소 변수 `COLLECT_RUNNER`를 `["ubuntu-24.04"]`로 두면 GitHub에서 돌고, 지우면 서버로 돌아갑니다.
EloBoard에서 받는 작업(명단 후보·경기)도 여기 있지만 꺼 두었습니다. 사이트가 자동 수집을 막아서, 운영자 허락을 받은 뒤 저장소 변수
`ELOBOARD_ALLOWED`를 `on`으로 두면 켜집니다. 꺼진 동안은 EloBoard에 요청하지 않고, 방송통계의 지난달 확정은 미룹니다.
먼저 테스트를 돌리고(서버에서는 같은 코드면 한 번만, `scripts/test_once.sh`), 실패하면 공유 DB에 쓰지 않고 멈춥니다. Poonggo나 YouTube 한 곳의 장애가 다른 작업을 막지 않습니다.

`sync_videos`는 추천영상에 등록된 숲 VOD의 빈 썸네일도 영상 페이지의 `og:image`로 채웁니다.
저장된 썸네일과 관리자 입력은 덮어쓰지 않으며, 가져오기 실패는 작업 결과에 남기고 다음 회차에 다시 시도합니다.

방송 중 표시는 이 파이프라인과 따로 돕니다: 오라클 서버(badges README '오라클 서버')의 systemd 타이머가 1분마다
`live/live_status.mjs`를 돌려 SOOP 전체 방송 목록을 훑고 `live_broadcasts`를 통째로 바꿉니다(`supabase/ststat.sql` 12번).
코드를 main에 올리면 `live-server.yml`이 테스트 뒤 서버(self-hosted 러너, 라벨 `oracle`)에 설치합니다(`/opt/ststat-live`, 설정은 `/etc/ststat-live.env`).
목록은 SOOP 공식 Open API(`openapi.sooplive.com/broad/list`)로 받고, 안 되면 예전 비공식 목록으로 한 번 더 시도합니다.
공식 API에는 GitHub 비밀값 `SOOP_CLIENT_ID`(SOOP Developers에서 Public 범위로 만든 앱의 client_id)가 필요하며, 없으면 비공식 목록만 씁니다.
마지막 수집 결과는 `live_scan_state`(어느 목록을 썼는지는 `info.source`)와 서버의 `journalctl -u ststat-live`에 남습니다.

멤버 공지(SOOP 방송국 게시판)도 같은 수집이 2분마다 활성 멤버의 첫 쪽을 훑어 저장합니다. Edge Function `member-notices`는
선택한 멤버의 첫 쪽(저장본)과 다음 쪽(2분 캐시, `supabase/notice-access.sql`)을 공개 GET으로 돌려줍니다.
즐겨찾기 전용 글까지 읽는 로그인 쿠키는 badges가 암호화해 갖고 있고, ststat은 서비스 역할만 부르는 `badge_notice_bridge_secret()`으로
badges `/api/shared-notices`에 물어 공지 칸만 받습니다(쿠키·암호키는 넘어오지 않음. 함수 비밀값 `BADGES_COOKIE_KEY`가 있으면 직접 풉니다).
쿠키·브리지가 실패하면 공개 읽기로 대신하고, 둘 다 실패하면 503을 줍니다. `member-notices`는 공개 읽기라 `verify_jwt=false`로 배포합니다.

시너지 월 누적(별풍선·방송시간·누적시청자)은 Poonggo 월간 API에서 받습니다. 뷰어십은 풍고가 주지 않아
1분마다 받는 방송 목록의 시청자 수로 직접 잽니다(`live/viewership.mjs` → `viewership_monthly`). 명단에 없는 사람까지 SOOP 전체를 재서
월 중간에 추가된 선수도 그달 값이 있고, 1일 0시부터 재지 못한 달은 비워 둡니다. 보내기 전 값은 서버 `/var/lib/ststat-live`에 있습니다.
트래키파이가
403으로 막혀(2026-11-13) 기본을 Poonggo로 돌렸습니다. GitHub 변수 `MONTHLY_SOURCE=trackify`면 트래키파이 월간 요약
(`/api/v1/p/soop/ranking/summary`, 한 번에 아이디 100개, 2026-10 운영자 이용 허락)에서 뷰어십까지 받습니다. 바꾸기 전 아카이브(2026-09-01~10-08)는 2026-10에 한 번
트래키파이 기준으로 다시 채웠습니다(별풍선·누적시청자는 하루 요약 합, 방송시간·뷰어십은 방송 기록의 시작·종료 시각을
날마다 나눈 값이고 10/1~10/8은 10/9 값을 넘지 않게 맞춤. 스폰 승패는 그대로).
트래키파이 월간 요약에서 방송이 통째로 빠진 경우(드물다)는 Supabase `missing_broadcasts` 표에 한 줄(아이디, 방송 시작·종료
시각(KST), 평균 시청자)을 넣으면 파이프라인이 그 달 방송시간·뷰어십에 더하고, 이미 게시된 지난 날에도 한 번 더합니다
(`applied_through`까지 반영됨). 트래키파이가 고치면 그 줄을 지웁니다.

## DB 적용

`supabase/ststat.sql` 한 파일을 Supabase SQL 편집기에 붙여 넣고 실행합니다(여러 번 실행해도 됩니다).
StarUniv 기본 표를 만드는 staruniv 저장소 `supabase/staruniv.sql`을 먼저 실행해 둬야 합니다.
파이프라인 표, 파생 통계, 공개 조회 뷰와 권한은 모두 이 파일에서만 관리합니다. 스키마를 바꾸는 코드는 이 파일을 먼저 실행한 뒤 배포합니다.

## 운영 메모

- **EloBoard 요청 간격은 최소 2초**(운영자 요청). `ELOBOARD_DELAY`는 늘릴 수만 있고, 2초 미만이나 잘못된 값은
  `collectors/eloboard.py`의 `MIN_DELAY`(2초)로 올라갑니다.
- EloBoard에서 받는 작업(명단·경기)은 하루 한 번만 돕니다(`scripts/eloboard_due.py`). 실패하면 다음 회차에 다시 받되,
  사이트가 403으로 막은 날은 더 요청하지 않고 다음 날 다시 봅니다. 이때 시너지의 지난달 확정은 미룹니다.
- 정기 수집은 이번 달 1일(매월 1~7일은 지난달 1일)부터 다시 읽습니다. 사라진 경기 삭제는 그 기간 안에서만,
  기간 경기 수의 2%(최소 50건)까지만 하고 넘으면 지우지 않습니다. 또 **두 번 연속 안 보인 경기만** 지웁니다
  (처음 안 보이면 `sync_jobs.metadata.pending_delete`에 적어 두고 다음 실행에서도 없을 때 삭제 - 수집 도중
  EloBoard 목록이 밀려 한 번 안 보인 경기를 지우지 않게).
  지우기 전에 원본 행을 `sync_jobs`(job_name `sync_eloboard_deleted_backup`)에 먼저 남깁니다 -
  그 행의 `metadata.rows`를 `elo_matches`에 upsert하면 되살아납니다.
- EloBoard 목록은 **경기 날짜순**이라 ID 순서와 다릅니다(지난 날짜로 늦게 등록된 경기는 뒤쪽 페이지에 있고
  ID가 더 큼). ID 크기로 수집 범위를 자르지 않습니다. 날짜 형식·범위(미래는 하루까지)·승자≠패자를 검사해
  거부한 행은 이유와 함께 `metadata.invalid_samples`에 남습니다.
- 방송통계의 스폰 승패는 매 실행 EloBoard 재수집 범위(또는 더 이른 소급 수정일)부터 어제까지 지금 경기
  기록으로 다시 세어, 바뀐 날만 다시 게시합니다(월말 확정된 달·ELO ID 소급 수정 포함). 경기·기간이 지난 성공 때와 같으면
  (`metadata.sponsor_refresh.key`) 지난 날을 다시 받지 않습니다. 방송통계를 처음
  게시한 뒤로 월말 스냅샷이 빠진 달은 `metadata.missing_month_end_snapshots`에 남습니다.
- Poonggo 응답에서 숫자가 아닌 값·음수·모양이 틀린 행은 오류로 멈추고(생략된 계정만 0), 여러 계정의 그달
  누적 별풍선이 절반 넘게 줄면 그 실행은 게시하지 않고 다음 실행에서 다시 받습니다.
- YouTube 쇼츠 판별·조회수를 알 수 없을 때는 0·False로 저장하지 않습니다(새 영상은 다음 실행에 재판별,
  기존 영상은 저장된 값 유지).
- 랭킹 최적화 결과가 유한하지 않거나, 수렴하지 않았는데 남은 기울기가 0.05를 넘으면 파생 작업이 실패로
  끝나 지금 게시된 스냅샷이 그대로 남습니다.
- `healthcheck`는 DB의 스키마 도장이 `supabase/ststat.sql` 맨 끝 지문과 같은지 확인합니다(다르면 SQL을 실행할
  때까지 뒤 작업을 멈춥니다). SQL을 고치면 맨 끝 지문도 바꿉니다(`pytest`가 맞는 값을 알려 줍니다). 명단 동기화가
  실패해도 기존 명단으로 뒤 작업을 계속합니다.
- 러너가 취소·강제 종료돼 `running`으로 남은 `sync_jobs` 행은 같은 작업이 다음에 시작할 때 3시간이 지났으면
  실패로 닫힙니다. 같은 이유로 남은 `building` 파생 스냅샷도 3시간이 지나면 다음 파생 계산 때 지워집니다.
- 파생 계산(`calculate_eloboard_stats`)은 경기를 ID 구간으로 나눠 동시에 읽고(정확한 행 수와 맞춰 봄),
  결과도 동시에 씁니다. 단계별 걸린 시간은 `sync_jobs.metadata.timings`에 남습니다.
  먼저 입력 지문(`elo_derived_source_signature()`: 경기·선수·형식·맵·티어표 + 계산 코드)을 활성 스냅샷의 것과 비교해,
  같으면 읽지 않고 건너뜁니다(`metadata.skipped`). 새 경기나 티어표 수정이 없는 회차의 Egress·로그를 아낍니다.
- 티어 랭킹 모델 설명과 계산 코드: `processors/staruniv_ranking.py`(파일 머리 설명).

### 랭킹과 엔트리 예상 승률

- `staruniv_ranking.py`는 기존 기본 실력 순위와 월별 이력을 유지합니다.
- `staruniv_prediction.py`는 승률 전용 실력·개인 종족전 성향·맵별 종족 효과를 함께 학습합니다.
  개인 종족 효과의 prior sigma는 0.25, 맵 효과는 0.30입니다. 상대전적·개인 맵 승률은 추가 가산하지 않습니다.
- 승률 모델은 `elo_prediction_models`에 별도 저장하고, 랭킹과 같은 파생 스냅샷을 활성화할 때 공개합니다.
  공개 API `elo_prediction_model()`은 활성 모델 하나만 반환하며 원본 테이블은 서비스 역할만 접근합니다.
- 모델이 없으면 프런트는 랭킹 점수로 임의의 승률을 만들지 않습니다.
- 수집 없이 모델만 다시 계산할 때는 Actions의 `Pipeline`을 `models_only`를 켜고 실행합니다.
  변경 없는 월별 랭킹 이력 캐시는 재사용합니다.
