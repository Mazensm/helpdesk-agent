from helpdesk_agent.knowledge import Article, KnowledgeBase, tokenize


def test_tokenize_drops_stopwords_pseudonyms_and_normalizes():
    assert tokenize("My Wi-Fi isn't working for <EMAIL_1>") == ["wifi", "isn", "work"]


def test_search_ranks_the_right_article(kb: KnowledgeBase):
    cases = {
        "vpn keeps disconnecting": "vpn-disconnects",
        "forgot my password": "password-reset",
        "mailbox full cannot send email": "mailbox-full",
        "suspicious email asking for gift cards": "phishing",
        "printer queue stuck": "printer-issues",
        "install zoom": "software-install",
    }
    for query, expected in cases.items():
        assert kb.search(query, 1)[0].article.id == expected, query


def test_unrelated_query_finds_nothing(kb: KnowledgeBase):
    assert kb.search("zzzz qqqq") == []


def test_summary_is_first_paragraph():
    article = Article("a", "Title", "# Title\n\nFirst part.\n\n## More\nSecond.")
    assert article.summary == "First part."


def test_empty_knowledge_base():
    assert KnowledgeBase([]).search("anything") == []
