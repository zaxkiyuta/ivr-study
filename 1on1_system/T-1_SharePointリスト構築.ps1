<#
================================================================================
 T-1  SharePoint リスト構築スクリプト（PnP PowerShell）
 1on1面談管理システム / 放射線科
--------------------------------------------------------------------------------
 このスクリプトは、申し送り書「4. データモデル」の5リスト（A〜E）を
 列定義まで含めて作成します。GUIでの手作業を減らすためのものです。

 ■ 特徴
   - 冪等（べきとう）性：何度実行してもエラーにならず、同じ結果になります。
     すでに存在するリスト・列は「作成済みです」と表示してスキップします。
   - 列の「内部名」を英語で固定します。画面に出る表示名は日本語です。
     （内部名を固定しておくと、Power Automate の式や JSON 書式が
       日本語のブレで壊れなくなります。ここは重要です。）
   - リストC（役職者限定メモ）だけ、権限の継承を切ります。

 ■ 前提となる知識（PowerShellに不慣れな方向け）
   - 「#」で始まる行はコメント（説明）で、実行されません。
   - 「$」で始まる言葉は「変数」で、値を一時的に入れておく箱です。
   - このファイルは .ps1 という拡張子の「スクリプト」です。
     1行ずつ手で打つのではなく、後述の手順でまとめて実行します。
================================================================================

 ■ 実行前の準備（初回だけ／1回で済みます）
 --------------------------------------------------------------------------------
 (1) PowerShell 7 を用意します（Windows標準の「Windows PowerShell 5.1」でも
     動きますが、7 を推奨します）。
        https://aka.ms/powershell から入手できます。

 (2) PnP PowerShell モジュールを入れます。PowerShell を「管理者として実行」して
     次の1行を実行してください（初回のみ）。
        Install-Module PnP.PowerShell -Scope CurrentUser

 (3) 情シスへの確認・依頼が必要な事項（このスクリプトを渡す前に）：
     - Microsoft 365 に「PnP Management Shell」または独自のアプリ登録（Entra ID）
       で SharePoint への接続許可があること。多くのテナントでは、初回接続時に
       管理者の同意（admin consent）が必要です。
     - サイトコレクション管理者、または対象サイトの「所有者」権限が必要です。
     - ★監査ログ（誰がいつ閲覧・編集したか）を取得できるかは、Microsoft 365 の
       ライセンスと監査設定によります。機微情報を扱うため、運用開始前に情シスへ
       「このサイトの監査ログが取得・保持されるか」を必ず確認してください。
       （申し送り書 6章・U-04）

 ■ 実行のしかた
 --------------------------------------------------------------------------------
 (1) 下の【設定】ブロックの $SiteUrl を、作成済みの SharePoint サイトURLに
     書き換えます。$ManagerGroupName は役職者グループ名に書き換えます。
 (2) PowerShell を開き、このファイルのある場所へ移動して実行します：
        cd "スクリプトを置いたフォルダのパス"
        ./T-1_SharePointリスト構築.ps1
     実行時に「スクリプトの実行がブロックされました」と出る場合は、いったん：
        Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
     を実行してから、もう一度スクリプトを実行してください
     （-Scope Process なので、そのウィンドウを閉じれば元に戻ります）。

 ■ 注意
   - このスクリプトは「リストと列」を作ります。SharePoint「サイト」そのものは
     事前にGUIで作成しておいてください（チームサイト推奨。名前は自由）。
   - ★サイトは「権限の継承なし」で新規作成し、一般職員には閲覧権限を
     一切与えないでください（申し送り書 3章・6章）。一般職員は Forms のみを
     使います。
================================================================================
#>

# ==============================================================================
# 【設定】ここだけ環境に合わせて書き換えてください
# ==============================================================================

# 対象の SharePoint サイトURL（末尾のスラッシュは付けない）
$SiteUrl = "https://contoso.sharepoint.com/sites/Radiology1on1"

# 役職者（技師長・主任など）が所属するセキュリティグループ／M365グループの表示名。
# リストの権限をこのグループに絞るために使います。
# ※事前に Entra ID / M365 でグループを作り、役職者を入れておいてください。
$ManagerGroupName = "放射線科_役職者"

# リストC（役職者限定メモ）だけを見せる、より狭いグループの表示名。
# 技師長・主任のみ。役職者グループの中でもさらに絞る想定です。
$ManagerOnlyGroupName = "放射線科_技師長主任"

# 部署の選択肢（リストB・Eの「部署」列に使う）。必要に応じて増やしてください。
$DepartmentChoices = @("放射線科", "IVR", "一般撮影", "CT", "MRI", "核医学", "その他")

# 面談間隔の既定値（日）。職員マスタの初期値。
$DefaultIntervalDays = 60

# ==============================================================================
# ここから下は原則そのままで動きます（内容の理解は不要）。
# ただし1行ずつ「何をしているか」をコメントしています。
# ==============================================================================

# スクリプト内でエラーが起きたら、その場で止める設定（原因が分かりやすくなる）。
$ErrorActionPreference = "Stop"

Write-Host "==== 1on1面談管理システム リスト構築を開始します ====" -ForegroundColor Cyan
Write-Host "接続先サイト: $SiteUrl"

# --- サイトへ接続する ---------------------------------------------------------
# -Interactive はブラウザが開いてサインインする方式。多要素認証(MFA)にも対応。
Connect-PnPOnline -Url $SiteUrl -Interactive

Write-Host "サイトへ接続しました。" -ForegroundColor Green


# ------------------------------------------------------------------------------
# 補助関数(1)：リストが無ければ作る（あれば何もしない）＝冪等性のかなめ
# ------------------------------------------------------------------------------
function Ensure-List {
    param(
        [string]$Title  # 作りたいリストの表示名
    )
    # 同名リストがすでにあるか探す。無ければ $null が返る（-ErrorAction で止めない）。
    $list = Get-PnPList -Identity $Title -ErrorAction SilentlyContinue
    if ($null -eq $list) {
        # 無かったので新規作成する（-Template GenericList は「カスタムリスト」）。
        $list = New-PnPList -Title $Title -Template GenericList -EnableVersioning
        Write-Host ("  [作成] リスト『{0}』を作成しました。" -f $Title) -ForegroundColor Green
    } else {
        # すでにあったのでスキップ（再実行時はここを通る）。
        Write-Host ("  [既存] リスト『{0}』は既にあります。スキップします。" -f $Title) -ForegroundColor DarkGray
    }
    return $list  # 呼び出し元へリストオブジェクトを返す
}


# ------------------------------------------------------------------------------
# 補助関数(2)：列（フィールド）が無ければ XML 定義から作る（あれば何もしない）
#   XML を使う理由：内部名(Name)と表示名(DisplayName)を別々に指定できるため。
#   内部名を英語で固定 → Power Automate や JSON 書式が日本語表記に依存しなくなる。
# ------------------------------------------------------------------------------
function Ensure-FieldFromXml {
    param(
        [string]$ListTitle,     # 対象リストの表示名
        [string]$InternalName,  # 列の内部名（英語・固定）
        [string]$FieldXml       # 列の定義XML
    )
    # その列がすでにあるか、内部名で確認する。
    $field = Get-PnPField -List $ListTitle -Identity $InternalName -ErrorAction SilentlyContinue
    if ($null -eq $field) {
        # 無いので XML から作成する。-AddToDefaultView で既定ビューにも表示する。
        Add-PnPFieldFromXml -List $ListTitle -FieldXml $FieldXml | Out-Null
        Write-Host ("    [列追加] {0} → {1}" -f $ListTitle, $InternalName) -ForegroundColor Green
    } else {
        Write-Host ("    [列既存] {0} → {1}（スキップ）" -f $ListTitle, $InternalName) -ForegroundColor DarkGray
    }
}


# ------------------------------------------------------------------------------
# 補助関数(3)：選択肢(Choice)列の XML を組み立てる
# ------------------------------------------------------------------------------
function New-ChoiceFieldXml {
    param(
        [string]$InternalName,     # 内部名
        [string]$DisplayName,      # 表示名
        [string[]]$Choices,        # 選択肢の配列
        [string]$Default = ""      # 既定値（任意）
    )
    # 選択肢を <CHOICE>..</CHOICE> の並びに変換する。
    $choiceXml = ""
    foreach ($c in $Choices) {
        $choiceXml += "<CHOICE>$c</CHOICE>"
    }
    # 既定値があれば <Default> を差し込む。
    $defaultXml = ""
    if ($Default -ne "") { $defaultXml = "<Default>$Default</Default>" }
    # Format='Dropdown' はドロップダウン表示。
    return "<Field Type='Choice' Name='$InternalName' DisplayName='$DisplayName' Format='Dropdown'>$defaultXml<CHOICES>$choiceXml</CHOICES></Field>"
}


# ==============================================================================
# リストA：事前シート（PreInterviewSheet）
#   一般職員が Forms で送った内容を Power Automate が格納する先。
# ==============================================================================
Write-Host "`n[リストA] 事前シート を構築します..." -ForegroundColor Cyan
$listA = "事前シート"
Ensure-List -Title $listA | Out-Null

# 提出者（ユーザー列）。Forms の回答者から Power Automate で入れる。
Ensure-FieldFromXml -ListTitle $listA -InternalName "Submitter" `
    -FieldXml "<Field Type='User' Name='Submitter' DisplayName='提出者' UserSelectionMode='PeopleOnly'/>"

# 面談予定日（日付）。時刻は不要なので Format='DateOnly'。
Ensure-FieldFromXml -ListTitle $listA -InternalName "InterviewDate" `
    -FieldXml "<Field Type='DateTime' Name='InterviewDate' DisplayName='面談予定日' Format='DateOnly'/>"

# 自己評価（数値 1〜5）。Min/Max で範囲を制限。
# ★Forms からはテキストで来るため、Power Automate 側で int() 変換すること（T-3参照）。
Ensure-FieldFromXml -ListTitle $listA -InternalName "SelfRating" `
    -FieldXml "<Field Type='Number' Name='SelfRating' DisplayName='自己評価' Min='1' Max='5' Decimals='0'/>"

# 話したいこと（複数行テキスト）。RichText='FALSE' でプレーンテキスト。
Ensure-FieldFromXml -ListTitle $listA -InternalName "TalkAbout" `
    -FieldXml "<Field Type='Note' Name='TalkAbout' DisplayName='話したいこと' NumLines='6' RichText='FALSE'/>"

# 困っていること（複数行テキスト）
Ensure-FieldFromXml -ListTitle $listA -InternalName "Troubles" `
    -FieldXml "<Field Type='Note' Name='Troubles' DisplayName='困っていること' NumLines='6' RichText='FALSE'/>"

# やってみたいこと（複数行テキスト）
Ensure-FieldFromXml -ListTitle $listA -InternalName "WantToTry" `
    -FieldXml "<Field Type='Note' Name='WantToTry' DisplayName='やってみたいこと' NumLines='6' RichText='FALSE'/>"

# 記録を控えてほしい（はい/いいえ）。本人が記録を望まない場合のフラグ。
Ensure-FieldFromXml -ListTitle $listA -InternalName "SuppressRecord" `
    -FieldXml "<Field Type='Boolean' Name='SuppressRecord' DisplayName='記録を控えてほしい'><Default>0</Default></Field>"

# ステータス（選択肢）。既定は「提出済」。
Ensure-FieldFromXml -ListTitle $listA -InternalName "SheetStatus" `
    -FieldXml (New-ChoiceFieldXml -InternalName "SheetStatus" -DisplayName "ステータス" -Choices @("提出済","面談実施済") -Default "提出済")

# 担当役職者（ユーザー列）。職員マスタから引いた値を入れる。
Ensure-FieldFromXml -ListTitle $listA -InternalName "AssignedManager" `
    -FieldXml "<Field Type='User' Name='AssignedManager' DisplayName='担当役職者' UserSelectionMode='PeopleOnly'/>"


# ==============================================================================
# リストB：面談記録（InterviewRecord）
# ==============================================================================
Write-Host "`n[リストB] 面談記録 を構築します..." -ForegroundColor Cyan
$listB = "面談記録"
Ensure-List -Title $listB | Out-Null

# 実施日
Ensure-FieldFromXml -ListTitle $listB -InternalName "ConductedDate" `
    -FieldXml "<Field Type='DateTime' Name='ConductedDate' DisplayName='実施日' Format='DateOnly'/>"

# 面談者（役職者）
Ensure-FieldFromXml -ListTitle $listB -InternalName "Interviewer" `
    -FieldXml "<Field Type='User' Name='Interviewer' DisplayName='面談者' UserSelectionMode='PeopleOnly'/>"

# 被面談者（一般職員）
Ensure-FieldFromXml -ListTitle $listB -InternalName "Interviewee" `
    -FieldXml "<Field Type='User' Name='Interviewee' DisplayName='被面談者' UserSelectionMode='PeopleOnly'/>"

# 部署（選択肢）
Ensure-FieldFromXml -ListTitle $listB -InternalName "Department" `
    -FieldXml (New-ChoiceFieldXml -InternalName "Department" -DisplayName "部署" -Choices $DepartmentChoices)

# コンディション評価（数値 1〜5）。面談者が記録する値。自己評価とは別項目。
Ensure-FieldFromXml -ListTitle $listB -InternalName "ConditionRating" `
    -FieldXml "<Field Type='Number' Name='ConditionRating' DisplayName='コンディション評価' Min='1' Max='5' Decimals='0'/>"

# トピック（複数行テキスト）
Ensure-FieldFromXml -ListTitle $listB -InternalName "Topics" `
    -FieldXml "<Field Type='Note' Name='Topics' DisplayName='トピック' NumLines='6' RichText='FALSE'/>"

# できていること（複数行テキスト）
Ensure-FieldFromXml -ListTitle $listB -InternalName "DoingWell" `
    -FieldXml "<Field Type='Note' Name='DoingWell' DisplayName='できていること' NumLines='6' RichText='FALSE'/>"

# 課題・支援が必要な点（複数行テキスト）
Ensure-FieldFromXml -ListTitle $listB -InternalName "ChallengesSupport" `
    -FieldXml "<Field Type='Note' Name='ChallengesSupport' DisplayName='課題・支援が必要な点' NumLines='6' RichText='FALSE'/>"

# 経過日数（数値）。定期フローで更新する（計算列は使わない：技術注意点参照）。
Ensure-FieldFromXml -ListTitle $listB -InternalName "ElapsedDays" `
    -FieldXml "<Field Type='Number' Name='ElapsedDays' DisplayName='経過日数' Decimals='0'/>"

# 関連事前シート（Lookup → リストA）。リストAが存在してから作る必要があるので後半でまとめて作成。


# ==============================================================================
# リストC：役職者限定メモ（ManagerOnlyMemo）
#   ★このリストだけ後で権限継承を切り、技師長・主任のみに限定する。
# ==============================================================================
Write-Host "`n[リストC] 役職者限定メモ を構築します..." -ForegroundColor Cyan
$listC = "役職者限定メモ"
Ensure-List -Title $listC | Out-Null

# メモ本文（複数行テキスト）。配置換の意向、支援方針など。
Ensure-FieldFromXml -ListTitle $listC -InternalName "Memo" `
    -FieldXml "<Field Type='Note' Name='Memo' DisplayName='メモ' NumLines='8' RichText='FALSE'/>"
# 関連面談記録（Lookup → リストB）は後半でまとめて作成。


# ==============================================================================
# リストD：アクションアイテム（ActionItem）
# ==============================================================================
Write-Host "`n[リストD] アクションアイテム を構築します..." -ForegroundColor Cyan
$listD = "アクションアイテム"
Ensure-List -Title $listD | Out-Null

# 担当者（ユーザー）
Ensure-FieldFromXml -ListTitle $listD -InternalName "Assignee" `
    -FieldXml "<Field Type='User' Name='Assignee' DisplayName='担当者' UserSelectionMode='PeopleOnly'/>"

# 期日（日付）
Ensure-FieldFromXml -ListTitle $listD -InternalName "DueDate" `
    -FieldXml "<Field Type='DateTime' Name='DueDate' DisplayName='期日' Format='DateOnly'/>"

# 完了（はい/いいえ）
Ensure-FieldFromXml -ListTitle $listD -InternalName "IsDone" `
    -FieldXml "<Field Type='Boolean' Name='IsDone' DisplayName='完了'><Default>0</Default></Field>"
# 関連面談記録（Lookup → リストB）は後半でまとめて作成。


# ==============================================================================
# リストE：職員マスタ（StaffMaster）
# ==============================================================================
Write-Host "`n[リストE] 職員マスタ を構築します..." -ForegroundColor Cyan
$listE = "職員マスタ"
Ensure-List -Title $listE | Out-Null

# 職員（ユーザー）
Ensure-FieldFromXml -ListTitle $listE -InternalName "Staff" `
    -FieldXml "<Field Type='User' Name='Staff' DisplayName='職員' UserSelectionMode='PeopleOnly'/>"

# 部署（選択肢）
Ensure-FieldFromXml -ListTitle $listE -InternalName "DepartmentE" `
    -FieldXml (New-ChoiceFieldXml -InternalName "DepartmentE" -DisplayName "部署" -Choices $DepartmentChoices)

# 担当役職者（ユーザー）。通知先の判定に使う。
Ensure-FieldFromXml -ListTitle $listE -InternalName "AssignedManagerE" `
    -FieldXml "<Field Type='User' Name='AssignedManagerE' DisplayName='担当役職者' UserSelectionMode='PeopleOnly'/>"

# 面談間隔の目安（数値・既定60日）
Ensure-FieldFromXml -ListTitle $listE -InternalName "IntervalDays" `
    -FieldXml "<Field Type='Number' Name='IntervalDays' DisplayName='面談間隔の目安' Decimals='0'><Default>$DefaultIntervalDays</Default></Field>"

# 在籍（はい/いいえ）。退職者の除外用。既定は「はい」。
Ensure-FieldFromXml -ListTitle $listE -InternalName "IsActive" `
    -FieldXml "<Field Type='Boolean' Name='IsActive' DisplayName='在籍'><Default>1</Default></Field>"


# ==============================================================================
# 参照(Lookup)列の作成
#   Lookup は「参照先リストのID」が必要なため、全リストを作った後にまとめて作る。
# ==============================================================================
Write-Host "`n[参照列] Lookup 列を作成します..." -ForegroundColor Cyan

# 参照先リストのIDを取得する（GUID）。
$listAId = (Get-PnPList -Identity $listA).Id.ToString()
$listBId = (Get-PnPList -Identity $listB).Id.ToString()

# 補助関数：Lookup 列が無ければ作る。
function Ensure-LookupField {
    param(
        [string]$ListTitle,      # 追加先リスト
        [string]$InternalName,   # 内部名
        [string]$DisplayName,    # 表示名
        [string]$TargetListId,   # 参照先リストのID(GUID)
        [string]$ShowField = "Title"  # 参照先で表示する列（既定はタイトル）
    )
    $field = Get-PnPField -List $ListTitle -Identity $InternalName -ErrorAction SilentlyContinue
    if ($null -eq $field) {
        # Lookup 列の XML。List 属性に参照先リストのIDを入れるのがポイント。
        $xml = "<Field Type='Lookup' Name='$InternalName' DisplayName='$DisplayName' List='{$TargetListId}' ShowField='$ShowField'/>"
        Add-PnPFieldFromXml -List $ListTitle -FieldXml $xml | Out-Null
        Write-Host ("    [参照列追加] {0} → {1}" -f $ListTitle, $InternalName) -ForegroundColor Green
    } else {
        Write-Host ("    [参照列既存] {0} → {1}（スキップ）" -f $ListTitle, $InternalName) -ForegroundColor DarkGray
    }
}

# リストB「関連事前シート」→ リストA を参照
Ensure-LookupField -ListTitle $listB -InternalName "RelatedPreSheet" -DisplayName "関連事前シート" -TargetListId $listAId

# リストC「関連面談記録」→ リストB を参照
Ensure-LookupField -ListTitle $listC -InternalName "RelatedRecord" -DisplayName "関連面談記録" -TargetListId $listBId

# リストD「関連面談記録」→ リストB を参照
Ensure-LookupField -ListTitle $listD -InternalName "RelatedRecordAI" -DisplayName "関連面談記録" -TargetListId $listBId


# ==============================================================================
# 権限設定
#   ★必須：作成後は必ず権限継承を切る（既定では親サイトから継承している）。
#   ここでは A/B/D/E を役職者グループ限定、C を技師長・主任限定にする。
# ==============================================================================
Write-Host "`n[権限] 権限継承を切り、役職者グループに限定します..." -ForegroundColor Cyan

# 補助関数：リストの権限継承を切り、指定グループにのみ権限を与える。
function Set-ListManagerOnly {
    param(
        [string]$ListTitle,       # 対象リスト
        [string]$GroupName,       # 権限を与えるグループ名
        [string]$RoleName = "編集"  # 付与するロール（日本語UIでは「編集」。英語UIなら"Edit"）
    )
    # (1) 継承を切る。-CopyRoleAssignments:$false で既存の権限を引き継がない。
    #     -ClearSubscopes は配下のアイテム個別権限も一旦そろえる。
    Set-PnPListPermission -Identity $ListTitle -InheritPermissions:$false -ErrorAction SilentlyContinue
    # ↑実装差異に備え、明示的に BreakRoleInheritance も行う。
    $list = Get-PnPList -Identity $ListTitle
    $list.BreakRoleInheritance($false, $true)   # (継承コピーしない, 個別権限クリア)
    Invoke-PnPQuery

    # (2) 指定グループへ権限を付与する。
    #     ロール名はテナントの表示言語に依存する。日本語テナントは「編集」「フルコントロール」等。
    Set-PnPListPermission -Identity $ListTitle -Group $GroupName -AddRole $RoleName
    Write-Host ("    [権限設定] 『{0}』を継承なし＋『{1}』に{2}権限で限定しました。" -f $ListTitle, $GroupName, $RoleName) -ForegroundColor Green
}

# A/B/D/E は役職者グループ限定
Set-ListManagerOnly -ListTitle $listA -GroupName $ManagerGroupName
Set-ListManagerOnly -ListTitle $listB -GroupName $ManagerGroupName
Set-ListManagerOnly -ListTitle $listD -GroupName $ManagerGroupName
Set-ListManagerOnly -ListTitle $listE -GroupName $ManagerGroupName

# ★リストC（役職者限定メモ）だけ、さらに狭い「技師長・主任」グループに限定する。
Set-ListManagerOnly -ListTitle $listC -GroupName $ManagerOnlyGroupName

Write-Host "`n注意：役職者グループ以外（一般職員）に、このサイト／リストの閲覧権限を" -ForegroundColor Yellow
Write-Host "      与えないでください。一般職員は Microsoft Forms のみを使います。" -ForegroundColor Yellow


# ==============================================================================
# 完了
# ==============================================================================
Write-Host "`n==== 構築が完了しました ====" -ForegroundColor Cyan
Write-Host "作成物：リストA〜E、各列、参照列、権限設定。"
Write-Host ""
Write-Host "【次にやること】"
Write-Host " 1. 各リストの『権限』画面で、継承が切れていること／役職者グループのみに"
Write-Host "    なっていることを目視確認する（特にリストCが技師長・主任のみか）。"
Write-Host " 2. T-2 のJSON列書式を、対象列の『列の設定 > この列の書式設定』へ貼り付ける。"
Write-Host " 3. T-3 の手順書に沿って Power Automate フローを作る。"
Write-Host ""
Write-Host "【未決／TODO（情シス確認・依頼者判断が必要）】"
Write-Host " - 監査ログの取得・保持が有効か（U-04）"
Write-Host " - 面談記録の保存期間、退職者の記録の扱い（U-03）→保持ラベル等は未実装"
Write-Host " - 一般職員に自分の記録を見せるか（U-01：現方針は見せない）"

# 接続を閉じる（後片付け）。
Disconnect-PnPOnline
