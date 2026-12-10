import json
from typing import Any
from urllib.parse import urlencode

import pytest
from bs4 import BeautifulSoup, Tag
from django.urls import reverse
from django.utils import timezone  # type: ignore
from pytest_django import asserts
from rest_framework import status
from rest_framework.test import APIClient
from wagtail.models import Locale

from home.models import ContentPageRating, HomePage, PageView
from home.serializers import ContentPageRatingSerializer, PageViewSerializer
from home.views import PageViewFilterSet

from .page_builder import (
    MBlk,
    MBody,
    PageBuilder,
    SBlk,
    SBody,
    UBlk,
    UBody,
    VarMsg,
    VBlk,
    VBody,
    WABlk,
    WABody,
)

PLATFORMS_EXCL_WHATSAPP = ["Viber", "Messenger", "USSD", "SMS"]
ALL_PLATFORMS_EXCL_WEB = PLATFORMS_EXCL_WHATSAPP + ["Whatsapp"]
ALL_PLATFORMS = ALL_PLATFORMS_EXCL_WEB + ["Web"]


def find_tag(parent: BeautifulSoup | Tag, *args: Any, **kwargs: Any) -> Tag:
    """Find a required HTML element and narrow BeautifulSoup's optional result type."""
    element = parent.find(*args, **kwargs)
    assert isinstance(element, Tag)
    return element


def get_string_attr(element: Tag, name: str) -> str:
    """Return a required string HTML attribute."""
    value = element.get(name)
    assert isinstance(value, str)
    return value


def get_classes(element: Tag) -> list[str]:
    """Return an element's CSS classes as strings."""
    value = element.get("class")
    assert isinstance(value, list)
    return [str(item) for item in value]


@pytest.fixture()
def api_client(django_user_model):
    creds = {"username": "test", "password": "test"}
    user = django_user_model.objects.create_user(**creds)
    client = APIClient()
    client.force_authenticate(user)
    return client


def find_options(soup, element_id):
    return [
        option.text.strip()
        for option in soup.find("select", id=f"id_{element_id}").find_all("option")
    ]


def test_homepage_redirect(api_client):
    """
    We redirect to admin from the base url, as admin is the homepage of the CMS.
    """
    response = api_client.get("/")
    assert response.url == "/admin/"


@pytest.mark.django_db
class TestPageRatings:
    def create_content_page(self):
        """
        Helper function to create pages needed for each test.
        """
        home_page = HomePage.objects.first()
        main_menu = PageBuilder.build_cpi(home_page, "main-menu", "Main Menu")

        bodies = [WABody("default page", [WABlk("default body")])]

        content_page = PageBuilder.build_cp(
            parent=main_menu, slug="default-page", title="default page", bodies=bodies
        )
        return content_page

    def test_page_rating_success(self, api_client):
        """
        Confirm that page ratings are created successfully when a comment is posted via the API
        """
        page = self.create_content_page()

        response = api_client.post(
            "/api/v2/custom/ratings/",
            {
                "page": page.id,
                "helpful": False,
                "comment": "lekker comment",
                "data": {"contact_uuid": "123"},
            },
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED

        response_data = response.json()
        response_data.pop("timestamp")
        latest_rating = ContentPageRating.objects.last()

        assert response.json() == {
            "id": latest_rating.id,
            "helpful": False,
            "comment": "lekker comment",
            "data": {"contact_uuid": "123"},
            "page": page.id,
            "revision": page.get_latest_revision().id,
        }

    def test_page_rating_uses_live_revision_when_draft_exists(self, api_client):
        page = self.create_content_page()
        live_revision = page.live_revision

        draft = page.get_latest_revision().as_object()
        draft.title = "Draft title"
        draft_revision = draft.save_revision()

        response = api_client.post(
            "/api/v2/custom/ratings/",
            {
                "page": page.id,
                "helpful": True,
            },
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["revision"] == live_revision.id
        assert response.json()["revision"] != draft_revision.id

    def test_page_rating_required_fields(self, api_client):
        """
        Ensure that the helpful, page and revision fields are required
        and rating is not created when these fields are missing
        TODO: validation error states that revision is required, but we dont need revision as per the previous test
        """
        response = api_client.post("/api/v2/custom/ratings/", {}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {
            "helpful": ["This field is required."],
            "page": ["This field is required."],
            "revision": ["This field is required."],
        }

    def test_page_rating_invalid_page(self, api_client):
        """
        Ensure that a rating cannot be made for a page that does not exist
        """
        response = api_client.post(
            "/api/v2/custom/ratings/", {"page": 123}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {
            "page": ["Page matching query does not exist."],
        }

    def test_get_ratings_based_on_timestamp(self, api_client):
        """
        The list endpoint returns the second rating filtered out by the timestamp of the first rating
        Note: this is the only option for filtering ContentPageRatings, see ContentPageRatingFilter
        """
        page = self.create_content_page()
        rating_first = page.ratings.create(
            revision=page.get_latest_revision(), helpful=False, comment="first"
        )
        rating_second = page.ratings.create(
            revision=page.get_latest_revision(), helpful=False, comment="second"
        )

        # fetch all ratings newer than rating_first
        response = api_client.get(
            "/api/v2/custom/ratings/",
            {"timestamp_gt": rating_first.timestamp.isoformat()},
        )

        results = response.json()["results"]

        assert len(results) == 1

        assert ContentPageRatingSerializer(instance=rating_second).data in results
        assert ContentPageRatingSerializer(instance=rating_first).data not in results

        results[0].pop("timestamp")
        assert results[0] == {
            "id": rating_second.id,
            "comment": "second",
            "page": page.id,
            "revision": page.get_latest_revision().id,
            "helpful": False,
            "data": {},
        }


@pytest.mark.django_db
class TestPageViews:
    def create_content_page(self):
        """
        Helper function to create pages needed for each test.
        """
        home_page = HomePage.objects.first()
        main_menu = PageBuilder.build_cpi(home_page, "main-menu", "Main Menu")

        bodies = [WABody("default page", [WABlk("default body")])]

        content_page = PageBuilder.build_cp(
            parent=main_menu, slug="default-page", title="default page", bodies=bodies
        )
        return content_page

    def test_get_views_based_on_timestamp(self, api_client):
        """
        The list endpoint returns the second page view that is created by filtering on the timestamp of the first
        Note: this is the only option for filtering ContentPageViews, see PageViewFilter
        """
        page = self.create_content_page()
        pageview_first = page.views.create(revision=page.get_latest_revision())
        pageview_second = page.views.create(revision=page.get_latest_revision())

        response = api_client.get(
            f"/api/v2/custom/pageviews/?{urlencode({'timestamp_gt': pageview_first.timestamp.isoformat()})}"
        )

        results = response.json()["results"]

        assert len(results) == 1

        assert PageViewSerializer(instance=pageview_second).data in results
        assert PageViewSerializer(instance=pageview_first).data not in results

        results[0].pop("timestamp")
        assert results[0] == {
            "id": pageview_second.id,
            "page": page.id,
            "revision": page.get_latest_revision().id,
            "data": {},
            "platform": "web",
            "message": None,
        }

    def test_page_view_uses_live_revision_when_draft_exists(self, api_client):
        page = self.create_content_page()
        live_revision = page.live_revision

        draft = page.get_latest_revision().as_object()
        draft.title = "Draft title"
        draft_revision = draft.save_revision()

        response = api_client.get(f"/api/v2/pages/{page.id}/?whatsapp=True")

        assert response.status_code == status.HTTP_200_OK
        page_view = PageView.objects.latest("id")
        assert page_view.page_id == page.id
        assert page_view.revision_id == live_revision.id
        assert page_view.revision_id != draft_revision.id


@pytest.mark.django_db
class TestEditPageView:
    def create_content_page(self, body_type=None):
        """
        Helper function to create pages needed for each test.
        """
        home_page = HomePage.objects.first()
        main_menu = home_page.get_children().filter(slug="main-menu").first()
        if not main_menu:
            main_menu = PageBuilder.build_cpi(home_page, "main-menu", "Main Menu")
        parent = main_menu

        bodies = []
        title = "Default title"
        msg_body = "Default body"
        var_body = "Default var body"

        if body_type == "Whatsapp":
            variation_messages = [VarMsg(var_body, gender="female")]
            bodies.append(
                WABody(
                    title,
                    [
                        WABlk(
                            msg_body,
                            variation_messages=variation_messages,
                        )
                    ],
                )
            )
        if body_type == "Messenger":
            bodies.append(MBody(title, [MBlk(msg_body)]))
        if body_type == "SMS":
            bodies.append(SBody(title, [SBlk(msg_body)]))
        if body_type == "USSD":
            bodies.append(UBody(title, [UBlk(msg_body)]))
        if body_type == "Viber":
            bodies.append(VBody(title, [VBlk(msg_body)]))

        content_page = PageBuilder.build_cp(
            parent=parent, slug="default-page", title="default page", bodies=bodies
        )
        return content_page

    def test_can_edit_page_that_exists(self, admin_client):
        """
        The edit page can be accessed on a page that exists
        """
        page = self.create_content_page()
        response = admin_client.get(f"/admin/pages/{page.id}/edit/")

        assert response.status_code == status.HTTP_200_OK

    def test_page_cannot_be_edited(self, admin_client):
        """
        The edit page cannot be accessed on a page that does not exist
        """
        response = admin_client.get("/admin/pages/10000/edit/")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_explorer_search_on_content_page_parent(self, admin_client):
        """
        Explorer search should work on nested ContentPage parents.
        """
        home_page = HomePage.objects.first()
        main_menu = home_page.get_children().filter(slug="main-menu").first()
        if not main_menu:
            main_menu = PageBuilder.build_cpi(home_page, "main-menu", "Main Menu")

        parent = PageBuilder.build_cp(
            parent=main_menu,
            slug="parent-page",
            title="Parent Page",
            bodies=[WABody("Parent", [WABlk("Parent body")])],
        )
        PageBuilder.build_cp(
            parent=parent,
            slug="child-page",
            title="Child Searchable",
            bodies=[WABody("Child", [WABlk("Child body")])],
        )

        response = admin_client.get(f"/admin/pages/{parent.id}/", {"q": "child"})
        assert response.status_code == status.HTTP_200_OK

    def test_contains_options_for_submission(self, admin_client):
        """
        The edit page has the option to Publish, Unpublish, Submit to Moderators approval or Save draft
        """
        page = self.create_content_page()
        response = admin_client.get(f"/admin/pages/{page.id}/edit/")

        soup = BeautifulSoup(response.content, "html.parser")

        page_actions = soup.get_text(" ", strip=True)

        assert "Save draft" in page_actions
        assert "Publish" in page_actions
        assert "Submit to Moderators approval" in page_actions
        assert "Unpublish" in page_actions

    def test_all_tabs_present(self, admin_client):
        """
        The edit page has all tabs for platforms and other page options
        """
        page = self.create_content_page()
        response = admin_client.get(f"/admin/pages/{page.id}/edit/")

        soup = BeautifulSoup(response.content, "html.parser")
        sections = soup.find_all("a", class_="w-tabs__tab")

        tabs = [tab.text.replace("()", "").strip() for tab in sections]

        assert tabs == [
            "Web",
            "Whatsapp",
            "SMS",
            "USSD",
            "Messenger",
            "Viber",
            "Promotional",
            "Settings",
        ]

    @pytest.mark.parametrize("platform", ALL_PLATFORMS_EXCL_WEB)
    def test_platform_basic_edit_forms_present(self, admin_client, platform):
        """
        A blank page has the basic elements necessary for the platforms.
        This only accounts for the heading, title, and body, as well as blank text boxes where relevant.
        """
        page = self.create_content_page()
        response = admin_client.get(f"/admin/pages/{page.id}/edit/")

        soup = BeautifulSoup(response.content, "html.parser")
        section = find_tag(
            soup, "section", class_="w-tabs__panel", id=f"tab-{platform.lower()}"
        )

        heading = find_tag(
            section, "h2", class_="w-panel__heading w-panel__heading--label"
        ).text.strip()
        title = find_tag(
            section, "label", id=f"id_{platform.lower()}_title-label"
        ).text.strip()
        body = find_tag(section, "h3", class_="w-field__label").text.strip()

        assert heading == platform
        assert title == f"{platform.capitalize()} title"
        assert body == f"{platform.capitalize()} body"

    def test_platform_basic_edit_forms_present_web(self, admin_client):
        """
        The web platform has different elements from the other platforms,
        unfortunately this means that we need to run a separate test for the elements
        """
        page = self.create_content_page()
        response = admin_client.get(f"/admin/pages/{page.id}/edit/")

        soup = BeautifulSoup(response.content, "html.parser")
        section = find_tag(soup, "section", class_="w-tabs__panel", id="tab-web")

        heading = find_tag(
            section, "h2", class_="w-panel__heading w-panel__heading--label"
        ).text.strip()
        title = find_tag(section, "label", id="id_title-label").text.strip()
        subtitle = find_tag(section, "label", id="id_subtitle-label").text.strip()
        body = find_tag(section, "h3", class_="w-field__label").text.strip()

        assert heading == "Web"
        assert title == "Title*"
        assert subtitle == "Subtitle"
        assert body == "Body"

    def test_promotional_form_for_search_engines(self, admin_client):
        """
        All expected elements, titles and text boxes,
        are present in the HTML form section for "for search engines"
        """
        page = self.create_content_page()
        response = admin_client.get(f"/admin/pages/{page.id}/edit/")

        soup = BeautifulSoup(response.content, "html.parser")
        section = find_tag(
            soup, "section", class_="w-tabs__panel", id="tab-promotional"
        )

        # For search engines
        for_search_engines_section = find_tag(
            section, "section", id="panel-child-promotional-for_search_engines-section"
        )
        for_search_engines_section_title = find_tag(
            for_search_engines_section,
            "h2",
            id="panel-child-promotional-for_search_engines-heading",
        ).text.strip()

        assert for_search_engines_section_title == "For search engines"

        slug = find_tag(
            for_search_engines_section, "label", id="id_slug-label"
        ).text.strip()
        slug_text_box = find_tag(
            for_search_engines_section, "input", type="text", id="id_slug"
        )

        assert slug == "Slug*"
        assert slug_text_box

        title_tag = find_tag(
            for_search_engines_section, "label", id="id_seo_title-label"
        ).text.strip()
        title_tag_box = find_tag(
            for_search_engines_section, "input", type="text", id="id_seo_title"
        )

        assert title_tag == "Title tag"
        assert title_tag_box

        meta_description = find_tag(
            for_search_engines_section, "label", id="id_search_description-label"
        ).text.strip()
        meta_description_box = find_tag(
            for_search_engines_section, "textarea", id="id_search_description"
        )

        assert meta_description == "Meta description"
        assert meta_description_box

    def test_promotional_form_for_site_menus(self, admin_client):
        """
        All expected elements, titles and text boxes,
        are present in the HTML form section for the "For site menu"
        """
        page = self.create_content_page()
        response = admin_client.get(f"/admin/pages/{page.id}/edit/")

        soup = BeautifulSoup(response.content, "html.parser")
        section = find_tag(
            soup, "section", class_="w-tabs__panel", id="tab-promotional"
        )

        # For site menus
        for_site_menus_section = find_tag(
            section, "section", id="panel-child-promotional-for_site_menus-section"
        )
        for_site_menus_section_title = find_tag(
            for_site_menus_section,
            "h2",
            id="panel-child-promotional-for_site_menus-heading",
        ).text.strip()
        assert for_site_menus_section_title == "For site menus"

        show_in_menus = find_tag(
            for_site_menus_section, "label", id="id_show_in_menus-label"
        ).text.strip()
        show_in_menus_check_box = find_tag(
            for_site_menus_section, "input", id="id_show_in_menus"
        )
        assert show_in_menus == "Show in menus"
        assert show_in_menus_check_box

    @pytest.mark.parametrize(
        "heading",
        [
            "Tags",
            "Triggers",
            "Quick Replies",
            "Rating",
            "Related pages",
        ],
    )
    def test_promotional_form_other_headings(self, admin_client, heading):
        """
        All titles are present in the promotional section of the HTML form
        """
        page = self.create_content_page()
        response = admin_client.get(f"/admin/pages/{page.id}/edit/")

        soup = BeautifulSoup(response.content, "html.parser")
        section = find_tag(
            soup, "section", class_="w-tabs__panel", id="tab-promotional"
        )

        minor_section = find_tag(
            section,
            "section",
            id=f"panel-child-promotional-{heading.lower().replace(' ','_')}-section",
        )
        minor_section_label = find_tag(
            minor_section,
            "h2",
            id=f"panel-child-promotional-{heading.lower().replace(' ','_')}-heading",
        ).text.strip()

        assert minor_section_label == heading

    @pytest.mark.parametrize("platform", ALL_PLATFORMS)
    def test_enable_platform_present(self, admin_client, platform):
        """
        All enable checkboxes are present in the settings section of the HTML form
        """
        page = self.create_content_page()
        response = admin_client.get(f"/admin/pages/{page.id}/edit/")

        soup = BeautifulSoup(response.content, "html.parser")
        section = find_tag(soup, "section", class_="w-tabs__panel", id="tab-settings")

        enable_platform_label = find_tag(
            section, "label", id=f"id_enable_{platform.lower().replace(' ','_')}-label"
        ).text.strip()
        enable_platform_checkbox = find_tag(
            section,
            "input",
            type="checkbox",
            id=f"id_enable_{platform.lower().replace(' ','_')}",
        )

        assert enable_platform_label == f"Enable {platform.lower()}"
        assert enable_platform_checkbox

    def test_whatsapp_block_with_variations(self, admin_client):
        page = self.create_content_page(body_type="Whatsapp")

        response = admin_client.get(f"/admin/pages/{page.id}/edit/")

        soup = BeautifulSoup(response.content, "html.parser")
        section = find_tag(soup, "section", class_="w-tabs__panel", id="tab-whatsapp")

        whatsapp_title = find_tag(section, "input", id="id_whatsapp_title")

        assert whatsapp_title.get("value") == "Default title"
        whatsapp_body = find_tag(section, "div", id="whatsapp_body")

        whatsapp_block = json.loads(
            get_string_attr(whatsapp_body, "data-w-block-arguments-value")
        )[0]
        variations = whatsapp_block[0]["value"]["variation_messages"][0]["value"]

        assert len(whatsapp_block) == 1
        assert whatsapp_block[0]["value"]["message"] == "Default body"

        assert len(whatsapp_block[0]["value"]["variation_messages"]) == 1
        assert variations["message"] == "Default var body"
        assert variations["variation_restrictions"][0]["value"] == ["female"]

    @pytest.mark.parametrize("platform", PLATFORMS_EXCL_WHATSAPP)
    def test_platform_blocks_content(self, admin_client, platform):
        page = self.create_content_page(body_type=platform)

        response = admin_client.get(f"/admin/pages/{page.id}/edit/")

        soup = BeautifulSoup(response.content, "html.parser")
        section = find_tag(
            soup, "section", class_="w-tabs__panel", id=f"tab-{platform.lower()}"
        )

        title = find_tag(section, "input", id=f"id_{platform.lower()}_title")
        assert title.get("value") == "Default title"

        platform_body = find_tag(section, "div", id=f"{platform.lower()}_body")

        platform_block = json.loads(
            get_string_attr(platform_body, "data-w-block-arguments-value")
        )[0]
        assert len(platform_block) == 1
        assert platform_block[0]["value"]["message"] == "Default body"


class TestUploadViews:
    # TODO: flesh out more tests for upload views
    def test_import_content_form_loads(self, admin_client):
        """
        The import page can be accessed at the expected url
        """
        response = admin_client.get("/admin/import/")

        assert response.status_code == status.HTTP_200_OK
        asserts.assertContains(response, "Upload Content")

    def test_form_has_all_expected_options(self, admin_client):
        """
        The upload form has all expected options:
            - heading
            - file upload field
            - csv and Excel file as file type options in a drop down
            - Yes and No as purge options in a drop down
            - All current locale and each locale as an option for the languages
        """
        response = admin_client.get("/admin/import/")
        soup = BeautifulSoup(response.content, "html.parser")

        heading = find_tag(soup, "h1").text.strip()
        assert heading == "Upload Content"

        form = find_tag(soup, "form")
        file_upload = find_tag(form, "input", type="file", id="id_file")
        assert file_upload

        assert find_options(form, "file_type") == ["CSV File", "Excel File"]
        assert find_options(soup, "purge") == ["No", "Yes"]

        all_locales = [locale.language_name for locale in Locale.objects.all()]
        assert find_options(form, "locale") == ["Import all languages"] + all_locales


class TestOrderedContentSetViews:
    def test_editor_with_add_permission_sees_add_button(
        self, client, django_user_model
    ):
        from django.contrib.auth.models import Group, Permission
        from django.contrib.contenttypes.models import ContentType

        user = django_user_model.objects.create_user(
            username="editor",
            password="pass",  # noqa: S106
            is_staff=True,
        )
        group, _created = Group.objects.get_or_create(name="Editors")
        permission = Permission.objects.get(
            content_type=ContentType.objects.get(
                app_label="home", model="orderedcontentset"
            ),
            codename="add_orderedcontentset",
        )
        group.permissions.add(permission)
        user.groups.add(group)
        client.force_login(user)

        response = client.get("/admin/snippets/home/orderedcontentset/")
        soup = BeautifulSoup(response.content, "html.parser")

        assert response.status_code == status.HTTP_200_OK
        assert soup.find("a", href="/admin/snippets/home/orderedcontentset/add/")

    def test_response_success(self, admin_client):
        response = admin_client.get("/admin/snippets/home/orderedcontentset/")
        assert response.status_code == status.HTTP_200_OK

    def test_buttons_present_in_view(self, admin_client):
        """
        The buttons are present in the view of the ordered content set.
        """
        response = admin_client.get("/admin/snippets/home/orderedcontentset/")
        soup = BeautifulSoup(response.content, "html.parser")

        add_ordred_content_set = find_tag(
            soup, "a", href="/admin/snippets/home/orderedcontentset/add/"
        )
        assert add_ordred_content_set

        download_xls = find_tag(
            soup, "a", href="/admin/snippets/home/orderedcontentset/?export=xlsx"
        )
        assert download_xls
        assert download_xls.text.replace("\n", "") == "Download XLSX"

        download_csv = find_tag(
            soup, "a", href="/admin/snippets/home/orderedcontentset/?export=csv"
        )
        assert download_csv
        assert download_csv.text.replace("\n", "") == "Download CSV"

        export_dropdown = find_tag(soup, "div", class_="w-dropdown-button")
        assert export_dropdown
        assert download_xls.parent == export_dropdown
        dropdown_content = find_tag(
            export_dropdown, "div", class_="w-dropdown__content", hidden=True
        )
        assert dropdown_content
        assert download_csv.parent == dropdown_content
        assert soup.find("div", class_="dropdown-toggle") is None

        import_button = find_tag(soup, "a", href="/admin/import_orderedcontentset/")
        assert import_button
        assert import_button.text.replace("\n", "") == "Import"

    def test_add_form_content_loads(self, admin_client):
        """
        The buttons are present in the view of the ordered content set.
        """
        response = admin_client.get("/admin/snippets/home/orderedcontentset/add/")
        soup = BeautifulSoup(response.content, "html.parser")

        assert (
            find_tag(soup, "title").text.strip().startswith("New: Ordered Content Set")
        )

        form = find_tag(soup, "form")
        assert [heading.text.strip() for heading in form.find_all("h2")] == [
            "Slug*",
            "Locale*",
            "Name*",
            "Profile fields",
            "Pages",
        ]

        name_field = find_tag(form, "input", type="text")
        assert name_field

    def test_ordered_content_categories(self, admin_client):
        """
        Profile fields and pages should have the correct options available
        """
        response = admin_client.get("/admin/snippets/home/orderedcontentset/add/")
        soup = BeautifulSoup(response.content, "html.parser")
        profile_fields = str(soup.find("div", {"id": "panel-profile_fields-content"}))

        assert "Gender" in profile_fields
        assert "Age" in profile_fields
        assert "Relationship" in profile_fields

        page_fields = str(soup.find("div", {"id": "panel-pages-content"}))

        assert "Time" in page_fields
        assert "Unit" in page_fields
        assert "Contact field" in page_fields


class TestContentPageModelAdminViews:
    def test_header_actions_stay_on_one_row(self, admin_client):
        from home.models import ContentPage

        home = HomePage.objects.first()
        home.add_child(instance=ContentPage(title="My title", slug="my-title"))
        response = admin_client.get("/admin/home/contentpage/")
        assert response.status_code == status.HTTP_200_OK
        soup = BeautifulSoup(response.content, "html.parser")
        assert "contentpage-admin" in get_classes(find_tag(soup, "body"))
        assert soup.find("link", href="/static/css/contentrepo-admin.css")
        table = find_tag(soup, "table", class_="listing")
        assert find_tag(table, "th", class_="column-slug")
        assert find_tag(table, "td", class_="field-slug")

        header_right = soup.select_one("header.w-header > .row > .right")
        assert header_right
        assert "header-right" not in get_classes(header_right)
        assert (
            len(header_right.find_all("div", class_="actionbutton", recursive=False))
            >= 2
        )
        actionbuttons = header_right.find_all(
            "div", class_="actionbutton", recursive=False
        )
        assert "Download XLSX" in actionbuttons[0].get_text()
        assert "Import" in actionbuttons[-1].get_text()
        if len(actionbuttons) == 3:
            assert "Add content page" in actionbuttons[1].get_text()

        export_dropdown = find_tag(soup, "div", class_="w-dropdown-button")
        assert export_dropdown
        export_parent = export_dropdown.parent
        assert isinstance(export_parent, Tag)
        assert export_parent.name == "div"
        assert "actionbutton" in get_classes(export_parent)


class TestOrderedContentImportView:
    def test_import_ordered_content(self, admin_client):
        """
        The import page can be accessed at the expected url
        """
        response = admin_client.get("/admin/import_orderedcontentset/")

        assert response.status_code == status.HTTP_200_OK
        asserts.assertContains(response, "Upload Ordered Content Sets")

    def test_ordered_form_has_all_expected_options(self, admin_client):
        """
        The upload form has all expected options:
            - heading
            - file upload field
            - csv and Excel file as file type options in a drop down
            - Yes and No as purge options in a drop down
            - All current locale and each locale as an option for the languages
        """
        response = admin_client.get("/admin/import_orderedcontentset/")
        soup = BeautifulSoup(response.content, "html.parser")

        heading = find_tag(soup, "h1").text.strip()
        assert heading == "Upload Ordered Content Sets"

        form = find_tag(soup, "form")
        file_upload = find_tag(form, "input", type="file", id="id_file")
        assert file_upload

        assert find_options(form, "file_type") == ["CSV File", "Excel File"]
        assert find_options(soup, "purge") == ["No", "Yes"]


class TestAssessmentImportView:
    def test_import_assessment(self, admin_client):
        """
        The import page can be accessed at the expected url
        """
        response = admin_client.get("/admin/import_assessment/")

        assert response.status_code == status.HTTP_200_OK
        asserts.assertContains(response, "Upload Content")

    def test_assessment_form_has_all_expected_options(self, admin_client):
        """
        The upload form has all expected options:
            - heading
            - file upload field
            - csv and Excel file as file type options in a drop down
            - Yes and No as purge options in a drop down
            - All current locale and each locale as an option for the languages
        """
        response = admin_client.get("/admin/import_assessment/")
        soup = BeautifulSoup(response.content, "html.parser")

        heading = find_tag(soup, "h1").text.strip()
        assert heading == "Upload Content"

        form = find_tag(soup, "form")
        file_upload = find_tag(form, "input", type="file", id="id_file")
        assert file_upload

        assert find_options(form, "file_type") == ["CSV File", "Excel File"]
        assert find_options(soup, "purge") == ["No", "Yes"]
        assert find_options(form, "locale") == ["Import all languages", "English"]


class TestWhatsAppTemplateImportView:
    def test_import_whatsapp_template(self, admin_client):
        """
        The import page can be accessed at the expected url
        """
        response = admin_client.get("/admin/import_whatsapptemplate/")

        assert response.status_code == status.HTTP_200_OK
        asserts.assertContains(response, "Upload Content")

    def test_whatsapp_template_form_has_all_expected_options(self, admin_client):
        """
        The upload form has all expected options:
            - heading
            - file upload field
            - csv and Excel file as file type options in a drop down
            - Yes and No as purge options in a drop down
            - All current locale and each locale as an option for the languages
        """
        response = admin_client.get("/admin/import_whatsapptemplate/")
        soup = BeautifulSoup(response.content, "html.parser")

        heading = find_tag(soup, "h1").text.strip()
        assert heading == "Upload Content"

        form = find_tag(soup, "form")
        file_upload = find_tag(form, "input", type="file", id="id_file")
        assert file_upload

        assert find_options(form, "file_type") == ["CSV File", "Excel File"]
        assert find_options(soup, "purge") == ["No", "Yes"]
        assert find_options(form, "locale") == ["Import all languages", "English"]


@pytest.mark.django_db
class TestPageViewReportView:
    def create_content_page(self, number_of_pages):
        """
        Helper function to create pages needed for each test.
        """
        home_page = HomePage.objects.first()
        main_menu = PageBuilder.build_cpi(home_page, "main-menu", "Main Menu")
        content_page_list = []
        for i in range(number_of_pages):
            bodies = [WABody(f"default page{i}", [WABlk(f"default body{i}")])]

            content_page = PageBuilder.build_cp(
                parent=main_menu,
                slug=f"default-page-{i}",
                title=f"default page{i}",
                bodies=bodies,
            )
            content_page_list.append(content_page)
        return content_page_list

    def test_template_rendering(self, admin_client):
        """
        The correct template is used and context data is rendered properly
        """
        url = reverse("page_view_report")
        response = admin_client.get(url)
        asserts.assertTemplateUsed(response, "reports/page_view_report.html")
        asserts.assertContains(response, "Page views")

    def test_platform_filter(self):
        """
        The filter returns correct data platform.
        """
        content_page = self.create_content_page(1)
        content_page = content_page[0]

        PageView.objects.create(
            timestamp="2023-01-01",
            page_id=content_page.id,
            revision_id=content_page.get_latest_revision().id,
            platform="web",
        )
        PageView.objects.create(
            timestamp="2024-01-01",
            page_id=content_page.id,
            revision_id=content_page.get_latest_revision().id,
            platform="whatsapp",
        )
        PageView.objects.create(
            timestamp="2024-01-15",
            page_id=content_page.id,
            revision_id=content_page.get_latest_revision().id,
            platform="whatsapp",
        )

        filterset = {"platform": "web"}
        filter_set = PageViewFilterSet(filterset, queryset=PageView.objects.all())
        filtered_queryset = filter_set.qs

        assert filtered_queryset.count() == 1

    def test_page_filter(self):
        """
        The filter returns correct data according to page.
        """
        content_page = self.create_content_page(2)
        content_page_one = content_page[0]
        content_page_two = content_page[1]

        PageView.objects.create(
            timestamp="2023-01-01",
            page_id=content_page_one.id,
            revision_id=content_page_one.get_latest_revision().id,
            platform="web",
        )
        PageView.objects.create(
            timestamp="2024-01-01",
            page_id=content_page_one.id,
            revision_id=content_page_one.get_latest_revision().id,
            platform="whatsapp",
        )
        PageView.objects.create(
            timestamp="2024-01-15",
            page_id=content_page_one.id,
            revision_id=content_page_one.get_latest_revision().id,
            platform="whatsapp",
        )
        PageView.objects.create(
            timestamp="2023-01-01",
            page_id=content_page_two.id,
            revision_id=content_page_two.get_latest_revision().id,
            platform="web",
        )
        PageView.objects.create(
            timestamp="2024-01-01",
            page_id=content_page_two.id,
            revision_id=content_page_two.get_latest_revision().id,
            platform="whatsapp",
        )

        filterset_data = {"page": content_page_one.id}
        filter_set = PageViewFilterSet(filterset_data, queryset=PageView.objects.all())
        filtered_queryset = filter_set.qs

        assert filtered_queryset.count() == 3

    def test_timestamp_filter_no_data(self):
        """
        The filter returns correct data according to timestamp.
        """
        content_page = self.create_content_page(1)
        content_page = content_page[0]

        content_page.views.create(revision=content_page.get_latest_revision())
        content_page.views.create(revision=content_page.get_latest_revision())
        start_date = timezone.now() - timezone.timedelta(days=90)
        end_date = timezone.now() - timezone.timedelta(days=91)
        filter_data = {"timestamp_0": start_date, "timestamp_1": end_date}

        pageview_exists = PageView.objects.filter(
            timestamp__range=[start_date, end_date]
        ).exists()
        assert pageview_exists is False

        filter_set = PageViewFilterSet(
            data=filter_data, queryset=PageView.objects.all()
        )
        filtered_queryset = filter_set.qs

        assert filtered_queryset.count() == 0


@pytest.mark.django_db
class TestKBArticleView:
    """Test the knowledge base article view."""

    def test_kb_article_exists(self, client):
        """Test that KB article 1 can be accessed."""
        response = client.get("/kb/1/")
        assert response.status_code == 200
        assert b"KB1 - Multiple Parents Error on Import" in response.content

    def test_kb_article_not_found(self, client):
        """Test that non-existent KB article returns 404."""
        response = client.get("/kb/999/")
        assert response.status_code == 404
        assert b"Article 999 not found" in response.content

    def test_kb_article_contains_markdown_rendered(self, client):
        """Test that markdown is properly rendered to HTML."""
        response = client.get("/kb/1/")
        assert response.status_code == 200
        # Check for HTML heading tags
        assert b"<h1>" in response.content
        assert b"<h2>" in response.content
        # Check for rendered code blocks
        assert b"<code>" in response.content
