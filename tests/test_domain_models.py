from app.domain.models import Provider, ProviderOptions, ReasoningEffort


def test_provider_options_defaults():
    options = ProviderOptions(
        provider=Provider.GPT,
        model="gpt-6.1-sol",
    )

    assert options.reasoning_effort == ReasoningEffort.MEDIUM
    assert options.web_search is False