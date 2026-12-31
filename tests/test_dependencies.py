"""Guards on the dependency ranges pyclifer declares."""

from importlib.metadata import requires

from packaging.requirements import Requirement


def _declared(name: str) -> Requirement:
    """Return the runtime requirement pyclifer declares for a distribution."""
    declared = [Requirement(line) for line in requires("pyclifer") or []]
    return next(item for item in declared if item.name == name and item.marker is None)


class TestExtraPlatformsRange:
    """Tests for the declared range of extra-platforms."""

    def test_the_release_dropping_the_helper_used_by_click_extra_is_excluded(self):
        """click-extra 9.5.1 imports a private helper that extra-platforms 16 removes."""
        assert not _declared("extra-platforms").specifier.contains("16.0.0")
