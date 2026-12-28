# MatNexus for HyperMesh - 화면 없는 부분: 설정, 통신, 카드 고르기, 모델에 등록.
#
# 카드 형식을 여기서 만들지 않는다. 서버가 내보낸 파일(웹에서 받는 것과 같은 것)을 받아
# HyperMesh 의 가져오기 명령으로 읽힌다. 값이 달라질 자리를 두지 않으려는 것이다.
#
# HyperMesh 의 Tcl 은 8.5 다(2026.1 에서 8.5.9). 8.6 에서 생긴 try · lmap · string cat ·
# `close 채널 write` 를 쓰면 확장을 불러오는 데서 멈춘다.

namespace eval ::MatNexus {
    variable config [dict create server "" token "" units "" purpose ""]
    variable log {}
    # HyperMesh 사용자 프로파일 이름 -> MatNexus 솔버 key(purposes.json).
    variable profiles {
        *optistruct* optistruct *radioss* openradioss *nastran* nastran
        *dyna* dyna *abaqus* abaqus *ansys* ansys
    }
}

# ── 기록 ────────────────────────────────────────────────────────────────────────

proc ::MatNexus::note {text} {
    variable log
    lappend log "[clock format [clock seconds] -format %H:%M:%S] $text"
    set log [lrange $log end-199 end]
}

# 문의할 때 붙여 넣는 글. 토큰은 싣지 않는다.
proc ::MatNexus::report {} {
    variable config
    variable log
    set version ?
    catch {set version [hm_info -appinfo VERSION]}
    set profile ?
    catch {set profile [hm_framework getuserprofile]}
    return [join [list "HyperMesh: $version" "Profile: $profile" "Tcl: [info patchlevel]" \
        "Server: [dict get $config server]" {*}$log] \n]
}

# ── 설정 ────────────────────────────────────────────────────────────────────────

proc ::MatNexus::config_path {} {
    if {[info exists ::env(APPDATA)]} {
        return [file join $::env(APPDATA) MatNexus hypermesh.conf]
    }
    return [file join [file normalize ~] .matnexus hypermesh.conf]
}

proc ::MatNexus::read_text {path} {
    set in [open $path r]
    fconfigure $in -encoding utf-8
    set text [read $in]
    close $in
    return $text
}

proc ::MatNexus::load_config {} {
    variable config
    variable home
    # 받은 꾸러미에 서버 주소가 적혀 있다. 사람이 고친 설정이 이긴다.
    foreach path [list [file join $home server.conf] [config_path]] {
        if {![file exists $path]} continue
        foreach line [split [read_text $path] \n] {
            if {[regexp {^(server|token|units|purpose)=(.*)$} [string trim $line] -> key value]} {
                dict set config $key $value
            }
        }
    }
}

proc ::MatNexus::save_config {} {
    variable config
    set path [config_path]
    file mkdir [file dirname $path]
    set out [open $path w]
    catch {file attributes $path -permissions 0600}
    fconfigure $out -encoding utf-8
    dict for {key value} $config {puts $out "$key=$value"}
    close $out
}

# ── JSON ────────────────────────────────────────────────────────────────────────
# 객체는 dict, 배열은 list, null 은 빈 글자, true/false 는 1/0. HyperMesh 에 tcllib 이
# 있다고 볼 수 없어 직접 읽는다.

proc ::MatNexus::json {text} {
    set at 0
    set value [json_value $text at]
    json_space $text at
    if {$at != [string length $text]} {error "JSON: $at 자리에 남은 글자"}
    return $value
}

proc ::MatNexus::json_space {text atName} {
    upvar 1 $atName at
    if {[regexp -indices -start $at {\A[ \t\r\n]+} $text hit]} {set at [expr {[lindex $hit 1] + 1}]}
}

proc ::MatNexus::json_string {text atName} {
    upvar 1 $atName at
    if {![regexp -indices -start $at {\A"((?:[^"\\]|\\.)*)"} $text all body]} {
        error "JSON: $at 자리에 글자열이 없음"
    }
    set at [expr {[lindex $all 1] + 1}]
    set raw [string range $text {*}$body]
    if {[string first "\\" $raw] < 0} {return $raw}
    set out ""
    set i 0
    set n [string length $raw]
    while {$i < $n} {
        set c [string index $raw $i]
        if {$c ne "\\"} {append out $c; incr i; continue}
        set c [string index $raw [incr i]]
        switch -- $c {
            n {append out \n} t {append out \t} r {append out \r} b {append out \b} f {append out \f}
            u {
                append out [format %c [scan [string range $raw $i+1 $i+4] %x]]
                incr i 4
            }
            default {append out $c}
        }
        incr i
    }
    return $out
}

proc ::MatNexus::json_value {text atName} {
    upvar 1 $atName at
    json_space $text at
    switch -- [string index $text $at] {
        "\"" {return [json_string $text at]}
        "\{" {
            incr at
            set out [dict create]
            json_space $text at
            if {[string index $text $at] eq "\}"} {incr at; return $out}
            while 1 {
                json_space $text at
                set key [json_string $text at]
                json_space $text at
                if {[string index $text $at] ne ":"} {error "JSON: $at 자리에 : 이 없음"}
                incr at
                dict set out $key [json_value $text at]
                json_space $text at
                set c [string index $text $at]
                incr at
                if {$c eq "\}"} {return $out}
                if {$c ne ","} {error "JSON: 객체가 안 닫힘"}
            }
        }
        "\[" {
            incr at
            set out {}
            json_space $text at
            if {[string index $text $at] eq "\]"} {incr at; return $out}
            while 1 {
                lappend out [json_value $text at]
                json_space $text at
                set c [string index $text $at]
                incr at
                if {$c eq "\]"} {return $out}
                if {$c ne ","} {error "JSON: 배열이 안 닫힘"}
            }
        }
    }
    if {[regexp -indices -start $at {\A(?:true|false|null|-?[0-9][0-9.eE+-]*)} $text hit]} {
        set word [string range $text {*}$hit]
        set at [expr {[lindex $hit 1] + 1}]
        return [string map {true 1 false 0 null ""} $word]
    }
    error "JSON: $at 자리를 읽을 수 없음"
}

# ── 통신 ────────────────────────────────────────────────────────────────────────

proc ::MatNexus::encode {text} {
    set out ""
    foreach c [split [encoding convertto utf-8 $text] ""] {
        if {[string match {[A-Za-z0-9_.~-]} $c]} {
            append out $c
        } else {
            append out [format %%%02X [scan $c %c]]
        }
    }
    return $out
}

# 받은 바이트를 그대로 돌려준다. body 가 있으면 POST.
proc ::MatNexus::fetch {path {body ""}} {
    variable config
    set server [string trimright [dict get $config server] /]
    set token [dict get $config token]
    if {$server eq "" || $token eq ""} {error "서버 주소와 토큰을 먼저 설정하세요."}
    set url $server/api$path
    if {[string match -nocase https:* $url] || [catch {package require http}]} {
        lassign [fetch_curl $url $token $body] status data
    } else {
        lassign [fetch_http $url $token $body] status data
    }
    note "[expr {$body eq "" ? "GET" : "POST"}] $path -> $status"
    if {$status == 200} {return $data}
    if {$status == 401} {error "토큰이 유효하지 않습니다. MatNexus 의 「HyperMesh 연결」 에서 새로 발급하세요."}
    set why "HTTP $status"
    catch {
        set found [json [encoding convertfrom utf-8 $data]]
        set why [dict get $found error message]
    }
    error $why
}

proc ::MatNexus::fetch_http {url token body} {
    set options [list -binary 1 -timeout 60000 -headers [list Authorization "Bearer $token"]]
    if {$body ne ""} {
        lappend options -type application/json -query [encoding convertto utf-8 $body]
    }
    if {[catch {::http::geturl $url {*}$options} request]} {
        note "http: $request"
        error "서버에 연결하지 못했습니다: $request"
    }
    set state [::http::status $request]
    set answer [list [::http::ncode $request] [::http::data $request]]
    ::http::cleanup $request
    if {$state ne "ok"} {error "서버가 답하지 않습니다($state)."}
    return $answer
}

# https 는 Windows 10 이상에 들어 있는 curl 로 부른다. Tcl 의 tls 꾸러미가 HyperMesh 에
# 있다고 볼 수 없다. 토큰은 명령줄(남이 볼 수 있다)이 아니라 표준 입력으로 준다.
proc ::MatNexus::fetch_curl {url token body} {
    # 답은 파일이 아니라 파이프로 받는다. 임시 폴더 이름에 시스템 인코딩에 없는 글자가 있으면
    # curl 이 그 파일을 못 연다. 상태 번호는 답 뒤에 세 글자로 붙는다. Tcl 8.5 는 파이프의 쓰는
    # 쪽만 닫을 수 없어 `<<` 로 준다. 그 글은 시스템 인코딩으로 나가므로 ASCII 여야 한다.
    set lines [list "url = \"$url\"" "header = \"Authorization: Bearer $token\"" \
        "write-out = \"%{http_code}\"" "max-time = 60" silent show-error]
    if {$body ne ""} {
        lappend lines "header = \"Content-Type: application/json\"" \
            "data = \"[string map {\\ \\\\ \" \\\"} $body]\""
    }
    if {[catch {
        set pipe [open |[list [curl_path] -K - << [join $lines \n]] rb]
        set data [read $pipe]
        close $pipe
    } why]} {
        catch {close $pipe}
        note "curl: $why"
        error "서버에 연결하지 못했습니다: $why"
    }
    return [list [string range $data end-2 end] [string range $data 0 end-3]]
}

proc ::MatNexus::curl_path {} {
    if {[info exists ::env(SystemRoot)]} {
        set found [file join $::env(SystemRoot) System32 curl.exe]
        if {[file exists $found]} {return $found}
    }
    return curl
}

proc ::MatNexus::get {path} {return [json [encoding convertfrom utf-8 [fetch $path]]]}
proc ::MatNexus::post {path body} {
    return [json [encoding convertfrom utf-8 [fetch $path $body]]]
}

proc ::MatNexus::temp_path {name} {
    set base /tmp
    foreach key {TEMP TMP TMPDIR} {
        if {[info exists ::env($key)]} {set base $::env($key); break}
    }
    set dir [file join [file normalize $base] matnexus_[pid]]
    file mkdir $dir
    return [file join $dir $name]
}

# ── 찾기 ────────────────────────────────────────────────────────────────────────

# 재료 이름과 적용 제품 · 부품 이름으로 찾아, 재료마다 목적별 준비 상태를 붙인다.
proc ::MatNexus::search {text} {
    set ids {}
    if {[string trim $text] eq ""} {
        set asks [list "/materials?limit=50"]
    } else {
        set word [encode [string trim $text]]
        set asks [list "/materials?limit=50&q=$word" "/materials?limit=50&use=$word"]
    }
    foreach ask $asks {
        foreach one [dict get [get $ask] items] {
            set id [dict get $one id]
            if {$id ni $ids} {lappend ids $id}
        }
    }
    if {[llength $ids] == 0} {return {}}
    set quoted {}
    foreach id $ids {lappend quoted "\"$id\""}
    return [post /fitting/purpose-readiness "{\"material_ids\":\[[join $quoted ,]\]}"]
}

# 이 재료가 그 솔버로 낼 수 있는 카드. purpose 가 비면 모든 목적에서 모은다. 목적에 맞는
# 것(full)이 앞이고, 한 형식은 한 번만 나온다.
proc ::MatNexus::choices {row solver purpose} {
    set full {}
    set basic {}
    foreach one [dict get $row purposes] {
        if {$purpose ne "" && [dict get $one key] ne $purpose} continue
        foreach found [dict get $one solvers] {
            if {[dict get $found key] ne $solver} continue
            foreach format [dict get $found formats] {
                if {![dict get $format ready]} continue
                if {[dict get $format level] eq "full"} {lappend full $format} else {lappend basic $format}
            }
        }
    }
    set out {}
    set seen {}
    foreach format [concat $full $basic] {
        if {[dict get $format key] in $seen} continue
        lappend seen [dict get $format key]
        lappend out $format
    }
    return $out
}

# 웹의 「받기」 와 같은 주소다. 바이트를 그대로 돌려준다.
proc ::MatNexus::deck {format units mid} {
    set card [dict get $format card_id]
    return [fetch "/fitting/cards/$card/export?format=[dict get $format key]&units=[encode $units]&mid=$mid"]
}

# ── HyperMesh ───────────────────────────────────────────────────────────────────

# 지금 모델의 솔버. 모르면 빈 글자.
proc ::MatNexus::model_solver {} {
    variable profiles
    if {[catch {hm_framework getuserprofile} found]} {return ""}
    foreach {pattern solver} $profiles {
        if {[string match -nocase $pattern $found]} {return $solver}
    }
    return ""
}

proc ::MatNexus::entity_ids {type} {
    if {[catch {hm_entitylist $type id} ids]} {return {}}
    return $ids
}

# 모델에 없는 재료 번호. 곡선 번호도 재료 번호에서 나오므로(Radioss 는 그대로 또는 *100+n,
# OptiStruct 는 *10+n) 그 자리까지 비어 있는 것을 고른다. 번호가 겹치면 HyperMesh 가 번호를
# 바꾸거나 덮어써서, 재료와 곡선의 짝이 맞는지 다시 확인해야 한다.
proc ::MatNexus::free_mid {} {
    set mats {}
    foreach id [entity_ids mats] {dict set mats $id 1}
    set curves {}
    foreach type {curves loadcols tables} {
        foreach id [entity_ids $type] {
            dict set curves $id 1
            dict set curves tens:[expr {$id / 10}] 1
            dict set curves hundreds:[expr {$id / 100}] 1
        }
    }
    set mid 1
    foreach id [dict keys $mats] {if {$id >= $mid} {set mid [expr {$id + 1}]}}
    while {[dict exists $curves $mid] || [dict exists $curves tens:$mid] \
            || [dict exists $curves hundreds:$mid]} {incr mid}
    return $mid
}

proc ::MatNexus::readers {} {
    variable home
    source -encoding utf-8 [file join $home readers.tcl]
    set out [dict create]
    foreach name [info locals] {
        if {$name in {home out}} continue
        dict set out $name [set $name]
    }
    return $out
}

# Radioss 파일을 HyperMesh 가 읽는 꼴로. 서버의 파일은 다른 덱이 #include 하는 것이라 버전과
# 단위를 적는 `/BEGIN` 이 없고, HyperMesh 는 「not a correct Radioss Block File (file version
# = 0)」 로 거절한다. 2026.1 에서 읽히는 것을 확인한 꼴(이슈 9)대로 바꾼다.
#   - 머리 설명은 `##` 로 적는다.
#   - `/UNIT/1` 은 주석으로 두고 같은 단위를 `/BEGIN` 에 적는다. 재료 줄 끝의 단위 번호(1)도
#     가리킬 곳이 없어지므로 뗀다.
# 물성값과 곡선 줄은 손대지 않는다.
proc ::MatNexus::hypermesh_radioss {data} {
    set lines [split $data \n]
    set at [lsearch -exact $lines /UNIT/1]
    set begins [lsearch -exact $lines /BEGIN]
    if {$at < 0 || $begins >= 0 || [lindex $lines 0] ne "#RADIOSS STARTER"} {
        error "받은 Radioss 파일의 머리가 예상과 다릅니다. MatNexus 관리자에게 알려 주세요."
    }
    # /UNIT/1 · 이름 · 칸 이름 · 단위 셋
    set units [lindex $lines $at+3]
    if {[llength [regexp -all -inline {\S+} $units]] != 3} {
        error "받은 파일에서 단위계를 읽지 못했습니다."
    }
    set out [list "#RADIOSS STARTER"]
    foreach line [lrange $lines 1 $at+3] {lappend out "##[string trimleft $line #]"}
    lappend out /BEGIN "#Runname" MatNexus "#   Invers      Irun" "      2024         0" \
        "#    Input_mass_unit   Input_length_unit     Input_time_unit" $units \
        "#     Work_mass_unit    Work_length_unit      Work_time_unit" $units
    foreach line [lrange $lines $at+4 end] {
        lappend out [regsub {^(/(?:MAT/LAW\d+|HEAT/MAT)/\d+)/1$} $line {\1}]
    }
    return [join $out \n]
}

# 받은 파일을 모델로 읽힌다. 새로 생긴 재료의 번호들을 돌려준다. 하나도 안 생기면 오류다 -
# 가져오기 명령은 못 읽은 파일에도 조용히 끝날 수 있다.
proc ::MatNexus::import_deck {data solver format mid} {
    set readers [readers]
    if {$solver eq "openradioss"} {set data [hypermesh_radioss $data]}
    set path [temp_path mnx_${mid}.[dict get $format extension]]
    set out [open $path wb]
    puts -nonewline $out $data
    close $out
    if {![dict exists $readers $solver]} {
        error "이 솔버의 자동 등록은 아직 지원하지 않습니다. 파일 > 가져오기로 읽으세요:\n$path"
    }
    lassign [dict get $readers $solver] reader options
    set before [entity_ids mats]
    set failed [catch {
        *createstringarray [llength $options] {*}$options
        *feinputwithdata2 $reader $path 0 0 0 0 0 1 [llength $options] 1 0
    } why]
    set made {}
    foreach id [entity_ids mats] {if {$id ni $before} {lappend made $id}}
    note "import $reader $path mid=$mid -> [expr {$failed ? "error: $why" : "ok"}], new mats: $made"
    if {[llength $made] == 0} {
        error "HyperMesh 가 이 파일에서 재료를 만들지 못했습니다[expr {$failed ? " ($why)" : ""}].\n파일 > 가져오기로 직접 읽어 보세요:\n$path"
    }
    if {!$failed} {file delete $path}
    return $made
}

# OptiStruct 파일에는 재료 이름 칸이 없다. MatNexus 이름을 붙여 알아보게 한다(값은 그대로).
proc ::MatNexus::name_material {id name} {
    set safe [string trim [regsub -all {[^A-Za-z0-9_.-]+} $name _] _]
    if {$safe eq ""} {return ""}
    set safe [string range $safe 0 59]
    if {![catch {hm_entityinfo exist mats $safe -byname} exists] && $exists} {append safe _$id}
    if {[catch {*setvalue mats id=$id name=$safe} why]} {
        note "rename: $why"
        return ""
    }
    return $safe
}

# 재료에 카드 번호와 형식을 붙여 둔다. 가져오기는 주석을 버리므로, 안 붙이면 나중에 이 재료가
# 어느 카드였는지 알 길이 없다. 메타데이터는 모델 파일에 함께 저장되고 해석 덱에는 안 나간다.
# 되읽어 확인한 결과를 1/0 으로 준다.
proc ::MatNexus::mark_material {id format} {
    set mark "[dict get $format card_code] [dict get $format key]"
    if {[catch {
        *createmark mats 1 $id
        *metadatamarkstring mats 1 MatNexus $mark
        *clearmark mats 1
        set back [hm_getvalue mats id=$id metadata_value=MatNexus]
    } why]} {
        note "metadata $id: $why"
        return 0
    }
    if {$back ne $mark} {note "metadata $id: '$back'"}
    return [expr {$back eq $mark}]
}

# 이 모델에서 플러그인으로 등록한 재료들: {번호 이름 카드 형식} 의 목록.
proc ::MatNexus::registered {} {
    set out {}
    foreach id [entity_ids mats] {
        # 붙인 적 없는 재료에서는 오류가 나거나 빈 글자가 온다.
        if {[catch {hm_getvalue mats id=$id metadata_value=MatNexus} mark]} continue
        if {![regexp {^(C-\d+) (\S+)$} $mark -> card format]} continue
        set name ""
        catch {set name [hm_getvalue mats id=$id dataname=name]}
        lappend out [list $id $name $card $format]
    }
    return $out
}

# 등록해 둔 재료를 서버의 최신 카드와 견준다. 답마다 where(모델의 재료들)를 붙여, 볼 것이
# 있는 재료부터 준다. 무엇이 다른지 적는 글은 서버가 만든다.
proc ::MatNexus::check {units} {
    set places [dict create]
    foreach one [registered] {
        lassign $one id name card format
        dict lappend places [list $card $format] [string trim "$id $name"]
    }
    if {[dict size $places] == 0} {return {}}
    set items {}
    foreach key [dict keys $places] {
        lappend items [format {{"card_code":"%s","format":"%s"}} {*}$key]
    }
    set answers [post /fitting/card-updates \
        "{\"items\":\[[join $items ,]\],\"units\":\"$units\"}"]
    set first {}
    set later {}
    foreach one $answers {
        set key [list [dict get $one card_code] [dict get $one format]]
        dict set one where [dict get $places $key]
        if {[dict get $one alert]} {lappend first $one} else {lappend later $one}
    }
    return [concat $first $later]
}

proc ::MatNexus::alerts {found} {
    set count 0
    foreach one $found {if {[dict get $one alert]} {incr count}}
    return $count
}

# 견준 결과를 사람이 읽을 글로.
proc ::MatNexus::check_text {found} {
    if {[llength $found] == 0} {
        return "이 모델에는 플러그인으로 등록한 MatNexus 재료가 없습니다."
    }
    set count [alerts $found]
    set lines [list [expr {$count
        ? "재료 [llength $found]종 중 ${count}종을 확인하세요."
        : "재료 [llength $found]종 모두 바꿀 것이 없습니다."}]]
    foreach one $found {
        set name [dict get $one material_name]
        lappend lines "" "[expr {[dict get $one alert] ? "\[확인\] " : ""}][expr {$name eq "" ? "?" : $name}] · [dict get $one card_code]"
        lappend lines "  모델의 재료: [join [dict get $one where] {, }]" "  [dict get $one message]"
        foreach change [dict get $one changes] {lappend lines "    $change"}
    }
    return [join $lines \n]
}

# 카드 하나를 모델에 등록한다. 사람에게 보일 한 줄을 돌려준다.
proc ::MatNexus::register {row format solver units} {
    set now [model_solver]
    if {$now ne "" && $now ne $solver} {error "지금 모델의 솔버와 다른 카드입니다."}
    set mid [free_mid]
    set made [import_deck [deck $format $units $mid] $solver $format $mid]
    set id [lindex $made 0]
    if {$solver ne "openradioss"} {
        set name [name_material $id [dict get $row material_name]]
        if {$name eq "" } {name_material $id [dict get $row material_code]}
    }
    set marked 1
    foreach one $made {if {![mark_material $one $format]} {set marked 0}}
    set text "등록했습니다: [dict get $row material_name], 재료 번호 [join $made {, }]"
    if {$made ne [list $mid]} {append text " (요청한 번호 ${mid} 와 다릅니다. 곡선 연결을 확인하세요)"}
    if {!$marked} {append text " (카드 번호를 남기지 못해 「모델 재료 확인」 에는 안 나옵니다)"}
    return $text
}

::MatNexus::load_config
