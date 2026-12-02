# Program Studio 최종 운영 체크리스트

최종 운영 배포 전에 코드 품질 검사와 별도로 확인해야 하는 계정·인프라 설정을 정리한 문서입니다. 이 항목은 저장소 코드만으로 강제할 수 없는 운영 경계입니다.

## 자동 준비상태 점검

저장소 측 운영 계약과 외부 설정 신호는 `운영 설정 준비상태 점검` workflow로 함께 확인합니다.

- 수동 실행: GitHub Actions → `운영 설정 준비상태 점검` → Run workflow
- 자동 실행: 관련 운영 설정 파일이 `main`에 변경될 때
- 검사 항목: `main` 보호 상태, WIF Secret 쌍, Firebase 인증 fallback, 관리자 Claim 마이그레이션 도구, Storage lifecycle 파일, Functions 용량/cleanup 계약
- WIF Secret 두 값이 모두 존재하면 실제 Google Cloud WIF 인증까지 수행
- WIF 인증 성공 후 실제 Storage bucket lifecycle과 `settings/admin` 대상의 `admin=true` Claim 상태를 읽기 전용으로 확인
- Secret 값 자체는 로그나 결과 파일에 출력하지 않음
- 외부 설정이 아직 미완료인 경우는 WARN, 저장소 계약 파손·WIF 반쪽 설정·CI 인증 완전 부재는 FAIL

로컬에서도 다음 명령으로 저장소 측 계약을 확인할 수 있습니다.

```bash
python3 scripts/check_operations_readiness.py --json-out /tmp/operations-readiness.json
```

## 1. GitHub main 보호

현재 `main`은 자동 Firebase 운영 배포의 기준 브랜치입니다. GitHub 저장소 설정에서 다음을 적용합니다.

- `main` 직접 push 제한
- pull request를 통한 변경만 허용
- force push 및 branch delete 금지
- 최신 품질 검사 통과를 병합 조건으로 지정
- 최소 필수 검사: `Repository quality gate`, `Modular app architecture`
- 운영 정책에 따라 PR preview 검사도 필수 검사로 추가

현재 `main protection` Ruleset이 활성화되어 있습니다. PR 병합, review thread 해결,
최신 필수 검사 통과를 요구하며 branch delete와 force push를 차단합니다. 별도의 방어
계층으로 `.github/workflows/firebase-deploy.yml`에서도 **push 이벤트의 운영 배포는
현재 main SHA와 정확히 일치하는 `main` 대상 병합 PR의 `merge_commit_sha`일 때만
진행**합니다. PR과 연결되지 않은 직접 push나 과거 PR 커밋의 강제 이동은 자동 운영
배포 단계에서 차단합니다. `workflow_dispatch`는 장애 복구용 수동 재배포 경로로
유지합니다.

## 2. 현재 회원 운영 정책과 즉시 승인 취소

현재 운영 정책은 **로그인 + 관리자 승인 완료**만을 사용 조건으로 합니다.

- FREE/PRO 구분 없음
- 일일/월간/프로그램별 사용횟수 제한 없음
- 승인 대기 또는 이용 중지 계정은 프로그램 진입 차단
- 승인 완료 계정은 운영 프로그램을 횟수 제한 없이 사용
- 기존 Firestore의 과거 `plan`, `programs`, 사용량 카운터 데이터는 접근 판단에 사용하지 않음

보호 프로그램을 이미 열어둔 일반 회원도 `user_permissions/{uid}`를 실시간 감시합니다. 관리자가 상태를 `pending` 또는 `suspended`로 변경하거나 권한 문서가 사라지면 클라이언트 캐시를 비우고 즉시 승인 대기 화면으로 이동합니다. 서버 API, Firestore Rules, Storage Rules의 승인 검사와 함께 적용하여 이미 열린 화면까지 승인 취소가 반영됩니다.

기존 운영 데이터에 남아 있는 과거 사용량 컬렉션과 `plan`/`programs` 필드는 배포가 안정된 뒤 별도 백업 후 삭제합니다. 현재 코드가 참조하지 않는지 먼저 확인하고 정리합니다.

향후 구독제로 전환할 때는 현재 승인 상태와 결제를 섞지 않고 서버 권한 모델로 별도 설계합니다.

- 결제 상태/구독 만료일은 서버 검증 결과를 권한 원천으로 사용
- 사용자 작업 단위 `action_id` 발급
- 필요할 경우 서버 transaction으로 quota 예약/커밋
- 동일 `action_id` idempotency 보장
- 작업 실패 시 차감 취소 또는 미커밋
- 클라이언트 localStorage/직접 Firestore 쓰기를 과금 기준으로 사용하지 않음

## 3. 사업자 직인 개인정보/보안 경계

사업자 공개 정보와 직인 이미지는 분리합니다.

- 공개 사업자 정보: `settings/business`
- 관리자 전용 직인: `settings/business_private`
- 공개 사업자 문서에는 `stampData` 쓰기를 Firestore Rules에서 금지
- 과거 `settings/business.stampData`가 남아 있는 레거시 문서는 관리자만 읽을 수 있도록 차단
- 관리자가 관리자 화면에 접속하면 기존 직인을 private 문서에 먼저 저장한 뒤 공개 필드를 삭제
- 공개 직인 필드 삭제가 완료된 뒤 사업자 일반 정보의 공개 읽기 복구
- 관리자 브라우저 `localStorage`에도 `stampData`를 남기지 않음
- 신규 직인 업로드는 PNG/JPEG/WebP, 원본 300KB 이하, 한 변 4096px 이하, 총 1,600만 화소 이하
- private 문서의 700,000자 상한은 과거 500KB 이미지의 Base64 변환본을 1회 안전 이전하기 위한 여유이며 신규 UI 제한은 계속 300KB

## 4. PDF 세션 저장 비용/문서 크기 경계

일반 PDF 편집기와 고급 PDF 편집기의 저장 세션은 동일한 기본 한도를 사용합니다.

- 기존 PDF 저장본은 10개를 초과하더라도 자동 삭제하지 않음(신규 저장 제한은 유지)
- 원본 PDF 한 파일: 최대 200MB
- 한 저장 세션 원본 PDF 합계: 최대 300MB
- 파일 수: 최대 50개
- 편집 상태 JSON: UTF-8 기준 최대 780KB

편집 상태와 원본 연결을 **Storage 업로드 전에 검증**하여, Firestore 문서 크기 한계 또는 잘못된 페이지 연결 때문에 수백 MB 원본을 먼저 업로드하는 상황을 줄입니다. Firestore Rules에서도 세션 스키마와 상태 문자열 크기, 총 원본 크기를 별도로 제한합니다.

## 5. AI 디자인 보관함 지속 저장 경계

AI 디자인 보관함은 사용자별 최근 100개를 운영 보관 상한으로 유지합니다.

- Firestore: `users/{uid}/ai_design_gallery/{designId}`
- Storage: `ai_design_gallery/{uid}/{designId}/preview.jpg`
- 최근 100개를 초과한 오래된 메타데이터와 연결 이미지는 하루 1회 서버 정리
- Firestore 문서가 사라진 고아 이미지는 24시간 유예 후 정리
- 서버 정리에서는 Firestore에 기록된 경로를 그대로 신뢰하지 않고 `uid + designId + preview.jpg` 정확한 소유 경로만 삭제 허용
- 프런트 보관함 조회도 최근 100개이므로 사용자 화면과 서버 보관 상한을 일치시킴

사용자별 저장 개수 상한을 변경할 때는 `MAX_SAVED_AI_DESIGNS`와 프런트 조회 `.limit(...)`을 함께 조정합니다.

## 6. Storage lifecycle 실제 버킷 적용 확인

애플리케이션은 `every 1 hours` 스케줄의 `cleanup_temporary_pdfs` function으로 `pdf_temp/`, `preflight_temp/`, `pdf_results/`의 임시 원본은 24시간, 생성 PDF 결과는 1시간 경과 후 정리합니다(실제 삭제는 시간별 실행까지 지연될 수 있음). 별도로 `cleanup_persistent_user_storage`는 `every 24 hours`마다 저장 PDF의 모든 참조를 보존하고 orphan 객체 및 비-PDF 보관 정책을 정리합니다. 장애 안전망으로 `storage-lifecycle.json`도 실제 Cloud Storage 버킷에 적용되어 있어야 합니다.

확인할 정책:

- `pdf_temp/`: age 1일 삭제
- `preflight_temp/`: age 1일 삭제
- `pdf_results/`: age 1일 삭제

Firebase 배포만으로 Cloud Storage lifecycle 파일이 자동 적용된다고 가정하지 않습니다. Google Cloud Console 또는 권한이 있는 GCS 관리 도구에서 실제 버킷 정책을 조회하여 확인합니다.

## 7. 관리자 Custom Claim 마이그레이션 완료

Firebase Auth의 `admin=true` Custom Claim을 유일한 관리자 권한 원천으로 사용합니다.
`settings/admin` 이메일 목록은 Claim 동기화 대상 명단일 뿐 런타임 권한 판단에는
사용하지 않습니다.

백엔드 가상환경에서 먼저 dry-run을 실행합니다.

```bash
cd backend
venv/bin/python scripts/sync_admin_claims.py
```

대상이 맞는지 확인한 뒤 적용합니다.

```bash
venv/bin/python scripts/sync_admin_claims.py --apply --revoke-missing
```

관리자는 적용 후 로그아웃/로그인 또는 토큰 갱신이 필요합니다. 마지막으로 검증합니다.

```bash
venv/bin/python scripts/sync_admin_claims.py --verify
```

`--verify`가 성공한 뒤 Firestore Rules, Storage Rules, Backend와 브라우저의 legacy
이메일 fallback을 제거했습니다. 이후 관리자 추가·변경 시에도 Claim 동기화와
`--verify`를 완료한 뒤 관리자가 ID token을 갱신하도록 합니다.

## 7-1. AI 서비스 전체 사용 한도 점검

관리자 AI 비용 화면에서 이미지 생성의 일간·월간 서비스 전체 시도 횟수 한도 설정 여부를 확인합니다.
`AI_IMAGE_DAILY_LIMIT` 또는 `AI_IMAGE_MONTHLY_LIMIT`가 0이거나 미설정이면 해당 기간 한도는 비활성입니다.
한도 설정은 실제 USD 비용이나 청구액의 상한을 의미하지 않으며, 실비는 OpenAI 관리 비용과 함께 모니터링합니다.

## 8. 대용량 PDF 부하 테스트

현재 운영 Function 설정은 비용 상한을 위해 `max_instances=2`를 유지하면서, 대용량 PDF 작업을 위해 **4GB 메모리와 600초 timeout**을 허용합니다. 승인 회원 수나 동시 사용량을 늘리기 전에 다음 시나리오를 측정합니다.

저장소에는 운영 부하를 실수로 발생시키지 않도록 보호된 테스트 도구가 포함되어 있습니다. 먼저 전송 크기용 fixture를 생성할 수 있습니다.

```bash
backend/venv/bin/python scripts/generate_pdf_load_fixture.py \
  --output /tmp/load-100mb.pdf \
  --size-mb 100
```

실행기는 확인 문자열이 없으면 항상 dry-run으로 끝나며 Storage 업로드나 API 호출을 하지 않습니다.

```bash
backend/venv/bin/python scripts/run_pdf_storage_load_test.py \
  /tmp/load-100mb.pdf \
  --jobs 3
```

실제 운영 부하 테스트는 승인된 점검 시간에만 진행합니다. 실행 전 승인 회원의 Firebase ID 토큰을 `FIREBASE_ID_TOKEN` 환경변수에 넣고, Google ADC/WIF에 `program-tool.firebasestorage.app` 업로드·삭제 권한이 있어야 합니다. 토큰 값은 명령줄 인자로 넘기지 않습니다.

```bash
export FIREBASE_ID_TOKEN='<approved-user-id-token>'
backend/venv/bin/python scripts/run_pdf_storage_load_test.py \
  /tmp/load-100mb.pdf \
  --jobs 3 \
  --report /tmp/pdf-load-test-report-100mb.json \
  --confirm RUN_PRODUCTION_LOAD
```

200MB 시나리오는 같은 방식으로 200MB fixture를 만들고 실행합니다. 중간 크기 동시 작업은 `--jobs 5`~`--jobs 10` 범위에서 수행합니다. 테스트 실행기는 각 요청을 고유한 `pdf_temp/{uid}/loadtest-...` 경로에 staging하고 동시에 처리 요청을 시작한 뒤 남은 입력/결과 객체를 정리합니다. 리포트에는 토큰이나 다운로드 URL을 저장하지 않고 HTTP 상태, request ID, 처리시간, 성공/실패 수, median/p95만 기록합니다.

fixture는 **전송 크기·Storage staging·대기열 검증용**으로 PDF 뒤에 padding을 붙인 파일입니다. CPU/메모리 렌더링 성능까지 판단할 때는 실제 복잡한 이미지·폰트·다페이지 PDF를 별도로 사용합니다.

- 100MB PDF 3개 동시 처리
- 200MB PDF 3개 동시 처리
- 중간 크기 작업 5~10개 동시 요청
- 암호화/복호화와 일반 PDF 작업 혼합
- 배경 이미지 처리 포함 작업

측정 항목은 대기시간, 429/5xx, timeout, Function 메모리, 실행시간, Storage egress입니다. 측정 결과 없이 `max_instances`를 올리지 않고, 실제 처리시간이 짧다면 메모리/timeout 하향도 검토합니다.

## 9. 보안 헤더 후속 강화

현재 CSP/HSTS/nosniff/frame 제한 등 기본 보안 헤더는 적용되어 있습니다. 다음은 호환성 영향이 커서 단계적으로 진행합니다.

- inline script/style 제거 후 CSP의 `unsafe-inline` 축소
- 외부 jsPDF 등 핵심 런타임 라이브러리 자체 Hosting 또는 무결성 검증
- CSP 변경 시 모든 주요 브라우저 smoke 재실행

운영 기능을 깨면서 한 번에 CSP를 강화하지 않습니다.

## 10. 운영 모니터링

최소 알림/관찰 항목:

- Cloud Functions 5xx와 timeout 증가
- scheduled cleanup function 실패
- Storage 사용량 및 egress 급증
- `pdf_temp/`, `preflight_temp/`, `pdf_results/`의 오래된 객체 잔존
- Firebase Auth/권한 401·403 급증
- GitHub production deployment 실패

## 11. 백업·복구 확인

저장소 배포가 정상이어도 Firestore/Storage 운영 데이터 복구 설정은 별도 확인이 필요합니다.

- Firestore PITR 또는 정기 백업 정책 활성 여부 확인
- 사용자 저장 프로젝트·세션·AI 디자인 보관함 데이터의 복구 범위 확인
- Cloud Storage soft delete/versioning/별도 백업 중 실제 적용 정책 확인
- 삭제·오작동 상황을 가정해 테스트 데이터 1건 이상 복원 절차 검증
- 복구 권한이 배포 서비스 계정보다 과도하게 넓지 않은지 확인

백업 기능이 켜져 있다는 사실만으로 완료 처리하지 않고, 실제 복원 절차와 담당 계정을 확인합니다.

## 12. Firebase CI 인증 WIF 전환 — 마지막 단계

GitHub Actions repository secrets에 Workload Identity Federation(WIF) 구성이 완료되어
워크플로가 단기 ADC 자격증명을 우선 사용합니다. 운영 준비상태 점검에서 실제 WIF
인증이 성공했고 PR preview와 production 전체 배포도 WIF로 통과했습니다. 기존
`FIREBASE_TOKEN`과 사용하지 않는 서비스 계정 Secret은 제거했습니다.

GitHub Actions repository secrets에는 아래 두 값이 함께 구성되어 있습니다.

- `GCP_WORKLOAD_IDENTITY_PROVIDER`
- `GCP_SERVICE_ACCOUNT`

검증 순서:

1. PR preview에서 `Google Cloud WIF 인증` 단계가 실행되는지 확인합니다.
2. 운영 배포에서도 같은 단계가 실행되고 Firebase 배포가 성공하는지 확인합니다.
3. 두 경로가 성공한 뒤에만 기존 `FIREBASE_TOKEN` secret을 제거합니다.
4. WIF 두 값 중 하나만 설정된 상태로 두지 않습니다. `scripts/firebase_ci.sh`는 불완전한 설정을 의도적으로 실패 처리합니다.

## 최종 배포 승인 기준

아래 조건을 모두 만족한 커밋만 `main`으로 병합합니다.

- Repository quality gate 성공
- Modular app architecture 성공
- Firebase Rules emulator 성공
- Firebase PR preview 및 실제 사용자 경로 smoke 성공
- 운영 외부 설정 체크리스트에서 미완료 항목을 명확히 기록
- 치명적/높음 등급의 알려진 코드 오류 없음

`main` 병합 후 자동 운영 배포 결과와 production smoke 상태까지 확인하여 배포를 종료합니다.
