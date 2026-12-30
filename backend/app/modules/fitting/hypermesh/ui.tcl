# MatNexus for HyperMesh - 창 하나: 찾기 -> 재료 고르기 -> 받을 파일 확인 -> 모델에 등록.

namespace eval ::MatNexus {
    variable w .matnexus
    variable ui
    array set ui {query "" solver "" purpose "" units "" format "" status "" busy 0 pending 0}
    variable solvers {}
    variable purposes {}
    variable basic_notes {}
    variable unit_systems {}
    variable rows {}
    variable offered {}
}

proc ::MatNexus::launch {} {
    variable w
    variable config
    package require Tk
    if {[winfo exists $w]} {
        wm deiconify $w
        raise $w
        refresh_solver
        run recheck
        return
    }
    build
    # 확장을 읽은 뒤에 다른 프로그램에서 토큰을 넣었을 수 있다.
    if {[dict get $config token] eq ""} load_config
    if {[dict get $config token] eq "" || [dict get $config server] eq ""} {
        settings
    } else {
        run connect
    }
}

proc ::MatNexus::build {} {
    variable w
    toplevel $w
    wm title $w "MatNexus"
    wm geometry $w 860x640
    wm minsize $w 640 480

    set top [ttk::frame $w.top -padding {10 10 10 4}]
    ttk::entry $top.query -textvariable ::MatNexus::ui(query)
    ttk::button $top.find -text "찾기" -command {::MatNexus::run find}
    ttk::button $top.settings -text "설정" -command ::MatNexus::settings
    ttk::button $top.check -text "모델 재료 확인" -command {::MatNexus::run check}
    pack $top.settings $top.check $top.find -side right -padx {6 0}
    pack $top.query -side left -fill x -expand 1
    bind $top.query <Return> {::MatNexus::run find}

    set pick [ttk::frame $w.pick -padding {10 4}]
    foreach {name text width} {solver "솔버" 12 purpose "사용목적" 16 units "단위계" 24} {
        ttk::label $pick.l$name -text $text
        ttk::combobox $pick.$name -state readonly -width $width -textvariable ::MatNexus::ui($name)
        pack $pick.l$name -side left -padx {0 4}
        pack $pick.$name -side left -padx {0 14}
    }
    bind $pick.solver <<ComboboxSelected>> ::MatNexus::show_rows
    bind $pick.purpose <<ComboboxSelected>> {::MatNexus::remember purpose; ::MatNexus::show_rows}
    bind $pick.units <<ComboboxSelected>> {::MatNexus::remember units; ::MatNexus::run preview}

    set body [ttk::panedwindow $w.body -orient vertical]
    set list [ttk::frame $body.list]
    ttk::treeview $list.tree -columns {code name card} -show headings -height 9 -selectmode browse \
        -yscrollcommand [list $list.bar set]
    foreach {column text width} {code "번호" 110 name "재료" 340 card "카드" 300} {
        $list.tree heading $column -text $text -anchor w
        $list.tree column $column -width $width -anchor w
    }
    $list.tree tag configure none -foreground #8a8a8a
    ttk::scrollbar $list.bar -command [list $list.tree yview]
    pack $list.bar -side right -fill y
    pack $list.tree -side left -fill both -expand 1
    bind $list.tree <<TreeviewSelect>> ::MatNexus::show_formats

    set card [ttk::frame $body.card -padding {0 8 0 0}]
    set line [ttk::frame $card.line]
    ttk::label $line.label -text "카드"
    ttk::combobox $line.format -state readonly -width 60 -textvariable ::MatNexus::ui(format)
    pack $line.label -side left -padx {0 4}
    pack $line.format -side left -fill x -expand 1
    bind $line.format <<ComboboxSelected>> {::MatNexus::run preview}
    ttk::label $card.warn -foreground #a15c00 -wraplength 820 -justify left
    set file [ttk::frame $card.file]
    text $file.text -height 12 -wrap none -state disabled -font TkFixedFont \
        -yscrollcommand [list $file.bar set]
    ttk::scrollbar $file.bar -command [list $file.text yview]
    pack $file.bar -side right -fill y
    pack $file.text -side left -fill both -expand 1
    pack $line -fill x
    pack $card.warn -fill x -pady 4
    pack $file -fill both -expand 1
    $body add $list -weight 1
    $body add $card -weight 1

    set foot [ttk::frame $w.foot -padding 10]
    ttk::button $foot.add -text "모델에 등록" -state disabled -command {::MatNexus::run add}
    ttk::label $foot.status -textvariable ::MatNexus::ui(status) -wraplength 660 -justify left
    pack $foot.add -side right
    pack $foot.status -side left -fill x -expand 1

    pack $top -fill x
    pack $pick -fill x
    pack $foot -side bottom -fill x
    pack $body -fill both -expand 1 -padx 10
    focus $top.query
}

# 서버를 기다리는 동안 창이 이벤트를 받는다. 두 번 눌러 두 번 등록되지 않게 막는다.
proc ::MatNexus::run {step} {
    variable ui
    variable w
    if {$ui(busy)} {
        # 기다리는 동안 다른 재료를 눌렀다 - 끝나면 그 재료를 다시 읽는다.
        if {$step eq "preview"} {set ui(pending) 1}
        return
    }
    set ui(busy) 1
    $w.foot.add state disabled
    $w configure -cursor watch
    set failed [catch {do_$step} why]
    set ui(busy) 0
    if {![winfo exists $w]} return
    $w configure -cursor {}
    if {$failed} {
        note "$step: $why"
        set ui(status) $why
    }
    if {$ui(pending)} {
        set ui(pending) 0
        run preview
    }
    update_add
}

proc ::MatNexus::do_connect {} {
    variable ui
    variable w
    variable config
    variable solvers
    variable purposes
    variable basic_notes
    variable unit_systems
    set ui(status) "연결하는 중..."
    update idletasks
    set solvers {}
    set purposes [list "" "전체"]
    foreach one [get /fitting/purposes] {
        lappend purposes [dict get $one key] [dict get $one label]
        dict set basic_notes [dict get $one key] [dict get $one basic_note]
        foreach solver [dict get $one solvers] {
            if {![dict exists $solvers [dict get $solver key]]} {
                lappend solvers [dict get $solver key] [dict get $solver label]
            }
        }
    }
    set unit_systems {}
    foreach one [get /fitting/unit-systems] {
        lappend unit_systems [dict get $one key] [dict get $one label]
        if {[dict get $one is_default]} {set default [dict get $one key]}
    }
    if {![dict exists $unit_systems [dict get $config units]]} {dict set config units $default}
    foreach {name table} [list solver $solvers purpose $purposes units $unit_systems] {
        $w.pick.$name configure -values [dict values $table]
    }
    set ui(units) [dict get $unit_systems [dict get $config units]]
    set kept [dict get $config purpose]
    set ui(purpose) [dict get $purposes [expr {[dict exists $purposes $kept] ? $kept : ""}]]
    refresh_solver
    do_find
    do_recheck
}

# 표에서 사람이 고른 이름의 key.
proc ::MatNexus::key_of {table label} {
    foreach {key text} $table {if {$text eq $label} {return $key}}
    return ""
}

proc ::MatNexus::remember {name} {
    variable ui
    variable config
    variable purposes
    variable unit_systems
    set table [expr {$name eq "units" ? $unit_systems : $purposes}]
    dict set config $name [key_of $table $ui($name)]
    save_config
}

# 솔버는 지금 모델이 정한다. 모델이 말하지 않을 때만 사람이 고른다.
proc ::MatNexus::refresh_solver {} {
    variable ui
    variable w
    variable solvers
    if {[llength $solvers] == 0} return
    set now [model_solver]
    if {[dict exists $solvers $now]} {
        $w.pick.solver configure -state disabled
        set ui(solver) [dict get $solvers $now]
    } else {
        $w.pick.solver configure -state readonly
        if {$ui(solver) eq ""} {
            set first [expr {[dict exists $solvers optistruct] ? "optistruct" : [lindex $solvers 0]}]
            set ui(solver) [dict get $solvers $first]
        }
    }
    show_rows
}

proc ::MatNexus::do_find {} {
    variable ui
    variable w
    variable rows
    variable solvers
    # 처음 연결이 실패했으면 여기서 다시 연결한다(그쪽이 찾기까지 한다).
    if {[llength $solvers] == 0} {return [do_connect]}
    set ui(status) "찾는 중..."
    update idletasks
    set rows [search $ui(query)]
    show_rows
    set ui(status) "재료 [llength $rows]종"
    if {[llength $rows] == 0} {set ui(status) "찾은 재료가 없습니다."}
}

proc ::MatNexus::show_rows {} {
    variable ui
    variable w
    variable rows
    variable solvers
    variable purposes
    set tree $w.body.list.tree
    $tree delete [$tree children {}]
    set solver [key_of $solvers $ui(solver)]
    set purpose [key_of $purposes $ui(purpose)]
    set later {}
    set index -1
    foreach row $rows {
        incr index
        set found [choices $row $solver $purpose]
        set head [list [dict get $row material_code] [dict get $row material_name]]
        if {[llength $found] == 0} {
            lappend later $index [list {*}$head "$ui(solver) 카드 없음"]
            continue
        }
        set text [dict get [lindex $found 0] label]
        if {[llength $found] > 1} {append text " 외 [expr {[llength $found] - 1}]"}
        $tree insert {} end -id $index -values [list {*}$head $text]
    }
    foreach {index values} $later {$tree insert {} end -id $index -values $values -tags none}
    show_formats
}

proc ::MatNexus::show_formats {} {
    variable ui
    variable w
    variable rows
    variable solvers
    variable purposes
    variable offered
    set offered {}
    set picked [lindex [$w.body.list.tree selection] 0]
    if {$picked ne ""} {
        set solver [key_of $solvers $ui(solver)]
        foreach one [choices [lindex $rows $picked] $solver [key_of $purposes $ui(purpose)]] {
            set text "[dict get $one label] · [dict get $one card_code]"
            if {[dict get $one card_status] ne "published"} {append text " · 초안"}
            lappend offered $text $one
        }
    }
    $w.body.card.line.format configure -values [dict keys $offered]
    set ui(format) [lindex $offered 0]
    run preview
}

proc ::MatNexus::chosen {} {
    variable ui
    variable offered
    if {$ui(format) eq "" || ![dict exists $offered $ui(format)]} {return ""}
    return [dict get $offered $ui(format)]
}

proc ::MatNexus::do_preview {} {
    variable ui
    variable w
    variable purposes
    variable basic_notes
    variable unit_systems
    set text $w.body.card.file.text
    $text configure -state normal
    $text delete 1.0 end
    $text configure -state disabled
    $w.body.card.warn configure -text ""
    set format [chosen]
    if {$format eq ""} return
    set units $ui(units)
    set data [deck $format [key_of $unit_systems $units] 1]
    set warn [list "단위계 ${units} 로 등록합니다. 모델의 단위계와 같은지 확인하세요."]
    # 모자란 까닭은 목적마다 다르다. 목적을 안 골랐으면 말할 수 없으므로 고르라고 한다.
    set purpose [key_of $purposes $ui(purpose)]
    if {$purpose eq ""} {
        lappend warn "사용목적을 고르면 그 목적에 맞는 카드인지 알려 줍니다."
    } elseif {[dict get $format level] eq "basic"} {
        lappend warn "이 목적에는 모자란 카드: [dict get $basic_notes $purpose]."
    }
    if {[dict get $format card_status] ne "published"} {lappend warn "아직 확정되지 않은 초안입니다."}
    lappend warn "재료 번호는 등록할 때 모델에서 빈 번호로 바뀝니다."
    $text configure -state normal
    $text insert end [encoding convertfrom utf-8 $data]
    $text configure -state disabled
    $w.body.card.warn configure -text [join $warn " "]
}

proc ::MatNexus::update_add {} {
    variable w
    $w.foot.add state [expr {[chosen] eq "" ? "disabled" : "!disabled"}]
}

proc ::MatNexus::do_add {} {
    variable ui
    variable w
    variable rows
    variable solvers
    variable unit_systems
    set row [lindex $rows [lindex [$w.body.list.tree selection] 0]]
    set ui(status) "등록하는 중..."
    update idletasks
    set ui(status) [register $row [chosen] [key_of $solvers $ui(solver)] [key_of $unit_systems $ui(units)]]
}

# ── 모델 재료 확인 ──────────────────────────────────────────────────────────────

proc ::MatNexus::do_check {} {
    variable solvers
    if {[llength $solvers] == 0} do_connect
    show_check [look]
}

# 창을 열 때마다 조용히 본다. 못 봐도 찾기와 등록은 막지 않는다 - 단추에 수가 안 붙을 뿐이다.
proc ::MatNexus::do_recheck {} {
    if {[catch look why]} {note "check: $why"}
}

# 견주고, 볼 것이 몇인지 단추에 적는다.
proc ::MatNexus::look {} {
    variable ui
    variable w
    variable unit_systems
    $w.top.check configure -text "모델 재료 확인"
    set found [check [key_of $unit_systems $ui(units)]]
    set count [alerts $found]
    if {$count} {$w.top.check configure -text "모델 재료 확인 ($count)"}
    return $found
}

proc ::MatNexus::show_check {found} {
    variable w
    set d $w.check
    if {![winfo exists $d]} {
        toplevel $d
        wm title $d "모델 재료 확인"
        wm geometry $d 640x420
        wm transient $d $w
        set f [ttk::frame $d.f -padding 10]
        text $f.text -wrap word -state disabled -font TkDefaultFont -yscrollcommand [list $f.bar set]
        ttk::scrollbar $f.bar -command [list $f.text yview]
        ttk::label $f.hint -foreground #6a6a6a -wraplength 460 -justify left \
            -text "카드 번호로 견줍니다. 등록한 뒤 모델에서 직접 고친 값은 보지 않습니다."
        ttk::button $f.again -text "새로고침" -command {::MatNexus::run check}
        grid $f.text -row 0 -column 0 -columnspan 2 -sticky nsew
        grid $f.bar -row 0 -column 2 -sticky ns
        grid $f.hint -row 1 -column 0 -sticky w -pady {8 0}
        grid $f.again -row 1 -column 1 -columnspan 2 -sticky e -pady {8 0}
        grid rowconfigure $f 0 -weight 1
        grid columnconfigure $f 0 -weight 1
        pack $f -fill both -expand 1
    }
    $d.f.text configure -state normal
    $d.f.text delete 1.0 end
    $d.f.text insert end [check_text $found]
    $d.f.text configure -state disabled
    raise $d
}

# ── 설정 ────────────────────────────────────────────────────────────────────────

proc ::MatNexus::settings {} {
    variable w
    variable config
    variable form
    set d $w.settings
    if {[winfo exists $d]} {raise $d; return}
    toplevel $d
    wm title $d "MatNexus 설정"
    wm transient $d $w
    wm resizable $d 1 0
    set form(server) [dict get $config server]
    set form(token) [dict get $config token]
    set f [ttk::frame $d.f -padding 14]
    foreach {row name text show} {0 server "서버 주소" "" 1 token "토큰" "*"} {
        ttk::label $f.l$name -text $text
        ttk::entry $f.$name -width 56 -show $show -textvariable ::MatNexus::form($name)
        grid $f.l$name -row $row -column 0 -sticky w -padx {0 8} -pady 4
        grid $f.$name -row $row -column 1 -sticky ew -pady 4
    }
    ttk::label $f.hint -text "「CAE 플러그인 › 토큰 발급」 에서 받습니다. Ansys · Abaqus 와 함께 씁니다."
    grid $f.hint -row 2 -column 1 -sticky w
    set b [ttk::frame $f.b]
    ttk::button $b.report -text "문의용 기록 복사" -command {
        clipboard clear
        clipboard append [::MatNexus::report]
    }
    ttk::button $b.ok -text "저장하고 연결" -command ::MatNexus::save_settings
    pack $b.ok $b.report -side right -padx {6 0}
    grid $b -row 3 -column 0 -columnspan 2 -sticky e -pady {12 0}
    grid columnconfigure $f 1 -weight 1
    pack $f -fill both -expand 1
    bind $d <Return> ::MatNexus::save_settings
}

proc ::MatNexus::save_settings {} {
    variable w
    variable config
    variable form
    dict set config server [clean_server $form(server)]
    if {[string trim $form(token)] ne ""} {dict set config token [string trim $form(token)]}
    save_connection
    destroy $w.settings
    run connect
}
