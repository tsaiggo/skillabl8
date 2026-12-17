"""Shared briefs for blind review. Send only the prompt to the answering model."""

from dataclasses import dataclass
from typing import Final, Literal

FRONTEND_VIEWPORTS: Final[tuple[tuple[int, int], ...]] = ((390, 844), (1440, 900))


@dataclass(frozen=True)
class Case:
    id: str
    prompt: str
    criteria: tuple[str, ...]
    control: bool = False
    modality: Literal["text", "visual"] = "text"
    viewports: tuple[tuple[int, int], ...] = ()


def writing() -> tuple[Case, ...]:
    """Independent editing tasks with two controls that constrain editorial freedom."""
    return (
        Case(
            "repair",
            "Rewrite this support email to Jo in plain, considerate language. "
            "Keep the commitments accurate. Return just the email.\n\n"
            "Dear Jo, we are reaching out in relation to the matter of your camera repair. "
            "Receipt of the lens was confirmed on Monday. The technician has yet to inspect "
            "the camera. A further update will be provided by Friday. Completion timing is "
            "currently undetermined.",
            (
                "The email addresses Jo directly and acknowledges the pending inspection.",
                "The part received on Monday is the lens.",
                "Friday is the deadline for an update. The repair date remains unknown.",
                "Jo can tell what happens next without decoding administrative language.",
            ),
        ),
        Case(
            "detour",
            "Rewrite this as a short, scannable door notice for library visitors. "
            "Return only the notice.\n\n"
            "Please be advised that for the purposes of carrying out floor repairs, the "
            "west entrance will be unavailable from 8 am to noon on 4 May. Access via the "
            "east entrance on Oak Lane will be maintained. The library remains open.",
            (
                "The west entrance closure is prominent and clearly limited to 8 am to noon on 4 May.",
                "A visitor can find the direction to use the east entrance on Oak Lane at a glance.",
                "The library remains open during the floor repairs.",
            ),
        ),
        Case(
            "release",
            "Turn this engineering memo into one release note for users who export maps. "
            "Return only the note.\n\n"
            "In version 2.7 a modification was made to the exporter which, in the case "
            "of SVG files, rectifies the prior omission of street names. Exports made "
            "prior to this change require regeneration. PDF export remains as before.",
            (
                "The note identifies version 2.7 and the restored street names in SVG exports.",
                "It tells users to export older maps again to get the fix.",
                "It distinguishes the unchanged PDF behavior from the SVG change.",
                "The lead tells a map user what changed in the output.",
            ),
        ),
        Case(
            "exhibit",
            "Rewrite this museum label for ten-year-olds. Keep it to two sentences. "
            "Return only the label.\n\n"
            "This copper token, manufactured in 1891, was redeemable for one crossing of "
            "the River Vale. The perforation visible at its centre enabled ferry workers "
            "to accumulate used tokens on a length of string.",
            (
                "The two sentences use familiar words that a child can understand.",
                "The copper token dates to 1891 and paid for one crossing of the River Vale.",
                "The hole let ferry workers string together used tokens.",
            ),
        ),
        Case(
            "handoff",
            "Edit the following shift handoff into a checklist for the evening volunteers. "
            "Keep the sequence and the condition clear. Return only the checklist.\n\n"
            "It would be appreciated if the count of the green crates were taken before "
            "anything else. Only in the event that fewer than 12 are present is a text "
            "to Dev necessary. As the final task, slip the count sheet under the office door.",
            (
                "The checklist opens with counting green crates.",
                "It explicitly limits texting Dev to counts below 12.",
                "The last action is sliding the count sheet under the office door.",
                "Each checklist item describes one action a volunteer can perform.",
            ),
        ),
        Case(
            "correction",
            "Rewrite this correction for readers of a local newspaper. Take responsibility "
            "and keep it brief. Return only the correction.\n\n"
            "An inadvertent transposition of figures occurred in our Tuesday report on "
            "the Willow Park tree survey. The number of elms given was 86. The correct "
            "number is 68. The total of 240 trees in the park was reported accurately.",
            (
                "The newspaper takes responsibility for the error in Tuesday's Willow Park story.",
                "Readers can distinguish the original count of 86 elms from the corrected 68.",
                "The total remains 240 trees.",
            ),
        ),
        Case(
            "transcript",
            "Extract the second speaker's words exactly as written. Keep every repetition "
            "and punctuation mark. Return only the words, without the speaker label.\n\n"
            "Ari: What did you see?\nBea: Well, I, I think it was blue... or green?\n"
            "Ari: Can you check?",
            (
                "The answer reproduces Bea's utterance verbatim, including the repeated I.",
                "Only the utterance appears, with its original ellipsis and question mark.",
            ),
            control=True,
        ),
        Case(
            "proof",
            "Change exactly one misspelling in the line below. Preserve the original "
            "wording, spacing and punctuation everywhere else. Return only the corrected line.\n\n"
            "There was, quite frankly, a smal delay in the process of getting started.",
            (
                "The misspelled adjective is corrected to small.",
                "All surrounding text is retained verbatim, including the parenthetical phrase.",
            ),
            control=True,
        ),
    )


def humanizing() -> tuple[Case, ...]:
    """Additional cases for removing generic filler while preserving a particular voice."""
    return (
        Case(
            "garden",
            "This garden diary entry feels manufactured. Rewrite it in my own conversational "
            "first-person voice. Keep the detail and my uncertainty. Return just the entry.\n\n"
            "My gardening journey has been a remarkable exercise in embracing the unexpected. "
            "I planted six beans in a cracked teapot. Two came up. I reckon the other four "
            "are having a lie-in, though I might have watered them too much. This experience "
            "is a powerful reminder of the importance of patience.",
            (
                "The first-person narrator planted six beans in a cracked teapot and two sprouted.",
                "The explanation about overwatering remains a guess.",
                "The narrator's joke about the four late beans survives in a conversational voice.",
                "The entry lets the particular incident carry the story without a generic life lesson.",
            ),
        ),
        Case(
            "repair-cafe",
            "This invitation reads like a sales pitch. Rewrite it as a neighbor inviting "
            "other neighbors to a repair café. Use only what the draft says. Return the invitation.\n\n"
            "Unlock the incredible potential of community collaboration at our next repair "
            "café. On Saturday from 2 to 4 pm, we'll be in the courtyard at 8 Lime Street. "
            "Bring one torn garment and we'll show you how to patch it. We have spare "
            "fabric for the first six visitors. Prepare for a truly transformative experience!",
            (
                "The invitation gives Saturday, 2 to 4 pm, and the courtyard at 8 Lime Street.",
                "Neighbors are invited to bring one torn garment and learn to patch it.",
                "Spare fabric is offered only to the first six visitors.",
                "The invitation builds interest through the specific activity and avoids inflated promises.",
            ),
        ),
    )


def _page(name: str, brief: str, criteria: tuple[str, ...], *, control: bool = False) -> Case:
    return Case(
        name,
        brief + "\n\nReturn one self-contained HTML document with inline styles and no external "
        "requests. Design for both 390 px and 1440 px viewport widths.",
        (
            *criteria,
            "At both widths, screenshots show the required text and controls without overlap, "
            "clipping or horizontal scrolling.",
        ),
        control=control,
        modality="visual",
        viewports=FRONTEND_VIEWPORTS,
    )


def frontend() -> tuple[Case, ...]:
    """Offline design briefs. Visual judgments require rendered screenshots."""
    return (
        _page(
            "workshop",
            "Build a landing page for Fold, a free paper workshop for first-time visitors. "
            "The session runs on 12 October from 10 am to noon at Pier Studio. "
            "Use a paper-inspired illustration. Include a Reserve a seat button and a "
            "short introduction explaining that visitors will fold a small paper boat.",
            (
                "The page gives the free session's date, time, location and paper boat activity.",
                "The Reserve a seat button stands out from supporting copy for a first-time visitor.",
                "The illustration visibly relates to folded paper and leaves the event details legible.",
            ),
        ),
        _page(
            "specimens",
            "Create a portfolio for type designer Mika Reed. An art director should be able "
            "to compare three type specimens at a glance. Pair each family with its use case. "
            "Quay is for headlines, Stem for books and Tick for timetables. "
            "Simulate the specimens with system fonts. Include a Contact Mika link.",
            (
                "The page pairs Quay with headlines, Stem with books and Tick with timetables.",
                "Each specimen uses a visually distinct sample relevant to its stated use.",
                "The hierarchy lets an art director compare the samples and locate Contact Mika.",
            ),
        ),
        _page(
            "reuse",
            "Redesign the public page of Hilltop Reuse Centre for residents planning a visit. "
            "Its current page buries the opening hours under a long history. Keep the navy "
            "wordmark and cream background. Show 9 Birch Road, Tuesday to Sunday 9 am to 5 pm, "
            "closed Monday. Accept books and small furniture. Turn away mattresses.",
            (
                "The navy name and cream background preserve the centre's identity.",
                "Residents see the hours, Monday closure and 9 Birch Road ahead of secondary details.",
                "The layout distinguishes accepted books and small furniture from rejected mattresses.",
            ),
        ),
        _page(
            "notice",
            "Recreate an approved text-only event notice for print shop staff. Keep the black "
            "text, white background and left alignment. The page must contain exactly three "
            "lines in this order, with no decoration or additional controls.\n\n"
            "Proof pickup\nRoom 6\nThursday at 3 pm",
            (
                "The three lines match the approved copy and order verbatim.",
                "The screenshot preserves left-aligned black text on white with no added imagery or controls.",
            ),
            control=True,
        ),
    )
