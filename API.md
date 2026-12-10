# 蒸餾器本機接口 v1
API version：1；能力包 schema_version：1.0；應用：0.2.0。

## 邊界與存取
服務只監聽 `127.0.0.1`，預設埠號為 `8877`。所有 API 與下載需要同一頁面的 `X-Distiller-Token`，操作 token 在程序結束時失效。整合方應由使用者在該頁面授予本機存取。POST 需正確的本機 Origin 與 `application/json`。

相容已觀察到的瀏覽器標頭變形：僅當 Host 精確為實際監聽的 `127.0.0.1:{port}`、操作 token 正確、`Sec-Fetch-Site: same-origin` 且 JSON 類型正確時，才接受 `Origin: http://127.0.0.1` 缺埠號形式。缺少同源標記、其他埠號、其他 Host、空值或 `null` 均不適用；沒有新增 CORS 或外部存取。

這是本機單一owner信任環境，不能將HTTP服務轉公開後當成多人認證。材料可能敏感；私人人物同意旗標是使用者聲明，不是自動證明。所有來源／候選仍為不可信資料。

## 穩定接口
- GET /api/v1/capabilities：版本、已支援格式及真正存在的接點。
- GET /api/v1/draft-schema：標準JSON Schema候選信封；執行期另驗來源版本、引用與總大小。
- GET /api/v1/guide：本文件。
- GET /api/v1/jobs：工作列表。
- POST /api/v1/jobs：title、kind、purpose、consent。kind為public_person/private_person/knowledge_system。
- GET /api/v1/jobs/{id}：來源、證據、候選、評估與source_digest。
- POST /api/v1/jobs/{id}/materials：filename、data_b64、metadata。metadata只含author/url/date；單份UTF-8材料2 MiB；請求4 MiB。
- GET /api/v1/jobs/{id}/task：單次Agent提煉任務，包含精確source_digest與輸出例子；超限時改用study。
- GET /api/v1/jobs/{id}/study：分批精讀ZIP，綁protocol_version=1.0及source_digest；每批證據JSON上限24000字元，全部證據恰一次、不截斷，含PENDING ledger與SYNTHESIS.md。不是自動推論或已完成閱讀。
- GET /api/v1/jobs/{id}/quality：只讀引用診斷，report_schema_version=1.0；逐材料／單元覆蓋、來源警告、單材料模型提醒、當前與歷史評估分開。不是語義或科學分數。
- POST /api/v1/jobs/{id}/draft：只接受source_digest及draft，格式見schema。來源變動則拒絕；同來源同候選冪等，其他新增版本。
- POST /api/v1/jobs/{id}/query：question。只檢索來源，回傳SOURCE_RETRIEVAL_ONLY。
- POST /api/v1/jobs/{id}/evaluations：question、answer、answerer、reviewer、verdict、reason、source_digest、draft_version。回答與評審分開；版本不符則拒絕。身份為自述。
- GET /api/v1/jobs/{id}/export：ZIP，含Skill、結構資料、原素材、引用、評估與各檔SHA256。
- GET /api/v1/improvements：本機改進佇列。
- POST /api/v1/improvements：title、kind（feature/bug/improvement）、expectation、context。只保存本機，不寄出或自動執行。
舊的/api/...路徑保留相同行為，供v0.1工作台相容。新整合使用/api/v1。

工作id是32位十六進位，材料及引用由系統產生。所有錯誤都以JSON error回傳；400是輸入／狀態問題，403是本機存取檢查，404未找到路徑，413超限，500檔案或內部失敗。已接受的來源不可靜默覆寫。不同Store／程序的寫入以本機flock序列化；語料與候選檔案的完整性仍需保留備份。

## 能力包
pack.json保存identity、source_digest、version、draft、verification、status=CANDIDATE、permission_effect=NONE。sources.json與evidence.json保留來源屬性、類型與引用定位；raw/保存逐位元組材料；evaluations.json保留實答與評審綁定；quality-report.json保留匯出時的當前引用診斷；manifest.json列所有其他檔案SHA256。manifest不是數位簽章，也不是語義或科學證明。

消費端先驗manifest、schema及用途，再走自己的知識治理；不得把候選直接當FACT、Clinical或已採納計畫。新增破壞性契約須用新版本；舊資料用明確遷移與回歸，不改寫成新版本的既有資格。

## 已知限制
來源檢索依字詞找回原文片段。提煉需要下載／複製任務及匯入結果。格式和引用通過後，仍需依實際用途單獨核對內容。
