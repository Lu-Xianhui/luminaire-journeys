from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_base_renders_physical_page_turn_layers(client):
    page = client.get("/index").get_data(as_text=True)

    assert 'class="page-turn-sheet" aria-hidden="true"' in page
    assert 'class="page-turn-sheet__leaf"' in page
    assert 'class="page-turn-sheet__crease"' in page
    assert "<noscript>" in page
    assert ".nav-toggle { display: none !important; }" in page
    assert ".fade-in, .fade-in-up, [data-reveal]" in page


def test_page_turn_uses_one_composited_leaf_instead_of_keyframed_clipping():
    css = (PROJECT_ROOT / "app/static/css/wabi-sabi.css").read_text(encoding="utf-8")

    assert "@keyframes paperLeafCover" in css
    assert "@keyframes paperLeafReveal" in css
    assert "translate3d(104%,0,0)" in css
    assert "clip-path: polygon(100% 82%" not in css
    assert "will-change: transform, clip-path" not in css
    assert ".page-turn-sheet__crease," in css
    assert "paperLeafCover 200ms" in css
    assert "paperLeafReveal 240ms" in css
    assert "--transition-slow: 340ms" in css
    assert "from { opacity:0; transform:translate3d(0,8px,0); }" in css
    assert "from { opacity:0; filter:blur(2px)" not in css
    assert ".page-transition::after { display: none !important; }" in css


def test_transition_script_keeps_navigation_and_motion_fallbacks():
    script = (PROJECT_ROOT / "app/static/js/transitions.js").read_text(encoding="utf-8")

    assert "right-to-left" in script
    assert "event.pointerType !== 'touch'" in script
    assert "motionQuery.addEventListener('change'" in script
    assert "if (!event.persisted) return" in script
    assert "document.visibilityState === 'visible'" in script
    assert "animationEvent.animationName === 'paperLeafCover'" in script
    assert "sessionStorage.removeItem(turnKey)" in script
    assert "window.cancelAnimationFrame(arrivalFrame)" in script
    assert "body.classList.contains('page-turn-arrival')" in script
    assert "destination.protocol !== 'http:'" in script
    assert "const leaveDuration = 200;" in script
    assert "const arrivalDuration = 240;" in script
    assert "const navigationCommitDelay = 140;" in script
    assert "arrivalDuration + 30" in script


def test_design_system_prefers_local_classic_faces_and_letterpress_navigation():
    css = (PROJECT_ROOT / "app/static/css/wabi-sabi.css").read_text(encoding="utf-8")

    assert '--font-display: "Garamond", "Palatino Linotype", "Book Antiqua"' in css
    assert '--font-round: "Monotype Corsiva", "Gabriola", "French Script MT"' in css
    assert ".nav-wabi::before {" in css
    assert "width='118' height='9'" in css
    assert ".nav-links a::after {" in css
