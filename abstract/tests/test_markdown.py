from abstract import markdown


def test_render_markdown__renders_html():
    assert (
        markdown.render_markdown("How much is the fish?")
        == "<p>How much is the fish?</p>"
    )


def test_render_markdown__keeps_line_breaks_by_default():
    assert "<br" in str(markdown.render_markdown("One line\ncontinues here."))


def test_render_markdown__drops_line_breaks_when_disabled():
    assert "<br" not in str(
        markdown.render_markdown("One line\ncontinues here.", line_breaks=False)
    )


def test_render_markdown__mermaid_block():
    fence = 3 * "`"
    html = str(
        markdown.render_markdown(f"{fence}mermaid\nflowchart TD\n  A --> B\n{fence}")
    )
    assert '<pre class="mermaid">flowchart TD\n  A --&gt; B</pre>' in html
    assert fence not in html


def test_render_markdown__mermaid_block_preserved_in_untouched_fences():
    fence = 3 * "`"
    html = str(markdown.render_markdown(f"{fence}python\nprint('hi')\n{fence}"))
    assert "print" in html
    assert 'class="mermaid"' not in html


def test_render_markdown__unclosed_mermaid_block():
    fence = 3 * "`"
    html = str(markdown.render_markdown(f"{fence}mermaid\nflowchart TD\n A --> B"))
    assert "flowchart" in html


def test_render_table_of_contents__renders_list():
    assert markdown.render_table_of_contents("# Level 1\n## Level 2\n###Level 3") == (
        '<div class="toc">\n'
        "<ul>\n"
        '<li><a href="#level-1">Level 1</a><ul>\n'
        '<li><a href="#level-2">Level 2</a><ul>\n'
        '<li><a href="#level-3">Level 3</a></li>\n'
        "</ul>\n"
        "</li>\n"
        "</ul>\n"
        "</li>\n"
        "</ul>\n"
        "</div>\n"
    )


def test_render_table_of_contents__depth():
    assert markdown.render_table_of_contents(
        "# Level 1\n## Level 2\n###Level 3", depth=2
    ) == (
        '<div class="toc">\n'
        "<ul>\n"
        '<li><a href="#level-1">Level 1</a><ul>\n'
        '<li><a href="#level-2">Level 2</a></li>\n'
        "</ul>\n"
        "</li>\n"
        "</ul>\n"
        "</div>\n"
    )


def test_render_table_of_contents__plain_depth():
    assert markdown.render_table_of_contents(
        "# Level 1\n## Level 2\n### Level 3",
        depth=2,
    ) == (
        '<div class="toc">\n'
        "<ul>\n"
        '<li><a href="#level-1">Level 1</a><ul>\n'
        '<li><a href="#level-2">Level 2</a></li>\n'
        "</ul>\n"
        "</li>\n"
        "</ul>\n"
        "</div>\n"
    )


def test_render_markdown__fenced_code():
    fence = "`" * 3
    document = f"{fence}python\nprint('hello')\n{fence}"
    html = markdown.render_markdown(document)
    assert '<div class="codehilite">' in html
    assert "<pre>" in html
