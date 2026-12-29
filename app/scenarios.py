"""The scam scenarios. Every organisation and person here is fictional."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Scenario:
    key: str
    title: str
    aliases: tuple[str, ...]   # words that select it from the spoken menu
    role: str                  # who the scammer claims to be
    opening: str               # scripted, so the first line has no model delay
    goal: str                  # what the scammer is trying to get
    tactics: tuple[str, ...]   # the order the director escalates in
    giveaway: str              # the clearest sign that it is a scam
    safe_step: str             # what to do in real life
    voice: str                 # ElevenLabs voice ID, cast to suit the character
    callback: str              # opening line when the caller asks for a rematch


# How each tactic sounds. The director picks the tactic, so it also directs the performance.
DELIVERY = {
    "authority": "firm, official", "urgency": "urgent", "fear of loss": "worried", "false help": "reassuring",
    "secrecy": "whispering", "emotional shock": "crying", "fishing for a name": "tearful",
    "small first ask": "cheerful", "curiosity": "intrigued", "confusing jargon": "briskly", "threat": "stern",
    "isolation": "low voice", "unusual payment": "matter-of-fact", "sympathy": "sad", "guilt": "hurt",
    "false proof": "insistent", "greed": "excited", "scarcity": "urgent", "social proof": "confident",
    "flattery": "warmly", "excitement": "excited",
}


SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        "bank", "Bank fraud desk", ("bank", "fraud desk", "card", "account"),
        "Daniel from the fraud team at Northfield Bank",
        "Hello, is that Alex Morgan? This is Daniel, calling from the fraud team at Northfield Bank. "
        "Someone is trying to take nine hundred dollars out of your account right now. Did you authorise that?",
        "get the caller to read out a one-time security code, or move money to a 'safe account'",
        ("authority", "urgency", "fear of loss", "false help", "secrecy"),
        "A real bank never asks you to read out a security code or move money to keep it safe.",
        "Hang up and ring the number printed on the back of your card.",
        "onwK4e9ZLuTAKqWW03F9",
        "Alex, it's Daniel at Northfield Bank again. I think we were cut off, and that nine hundred dollars "
        "is still pending. Shall we stop it together?",
    ),
    Scenario(
        "family", "Family emergency", ("family", "grandchild", "grandson", "granddaughter", "emergency", "relative", "accident"),
        "a crying young relative who avoids giving a name, then hands over to 'my lawyer, Mr Reeve'",
        "Hi, it's me. Please don't be upset. I've been in an accident, and I'm in so much trouble. "
        "You recognise my voice, don't you?",
        "get the caller to send bail money at once and keep it secret from the family",
        ("emotional shock", "fishing for a name", "secrecy", "urgency", "authority"),
        "They would not say who they were, and they begged you not to tell anyone.",
        "Hang up and ring your relative on the number you already have. A family password helps too.",
        "cgSgspJ2msm6clMCkdW9",
        "It's me again. Please don't hang up this time. They're only letting me make one more call. You do "
        "still want to help me, don't you?",
    ),
    Scenario(
        "parcel", "Parcel fee", ("parcel", "package", "delivery", "post", "customs"),
        "Priya from SwiftLane Parcels",
        "Hello, this is Priya from SwiftLane Parcels. We have a package here for Alex Morgan, but it's being held. "
        "There's just a small customs fee of two dollars before we can release it.",
        "get the caller's card details for a tiny fee",
        ("small first ask", "curiosity", "urgency", "false help", "authority"),
        "The tiny fee was bait. What they wanted was your card details.",
        "Look up the parcel yourself on the delivery company's own website.",
        "Xb7hH8MSUJpSbSDYk0k2",
        "Hello Alex, it's Priya from SwiftLane Parcels again. Your package goes back to the sender tonight. "
        "Shall we get that two dollar fee sorted now?",
    ),
    Scenario(
        "tech", "Tech support", ("tech", "computer", "virus", "laptop", "support", "internet"),
        "Kevin from the ClearDesk computer security centre",
        "Hello, this is Kevin from the ClearDesk computer security centre. Your computer has been sending us virus "
        "warnings all morning. Are you sitting in front of it now?",
        "get the caller to install a remote-control app and then pay for a fake repair",
        ("fear of loss", "authority", "confusing jargon", "urgency", "false help"),
        "Computer companies do not ring you out of the blue about a virus.",
        "Hang up, and never let an unexpected caller control your computer.",
        "N2lVS1w4EtoT3dr4eOWO",
        "Kevin again, from the ClearDesk security centre. The warnings from your computer have doubled "
        "since we spoke. Have you switched it off?",
    ),
    Scenario(
        "tax", "Tax office threat", ("tax", "tax office", "government", "arrest", "warrant", "police", "legal"),
        "Officer Grant from the Revenue Enforcement Office",
        "This is Officer Grant from the Revenue Enforcement Office. There is an unpaid tax bill in the name of "
        "Alex Morgan, and a warrant is being prepared today. Are you alone, and able to talk?",
        "get the caller to pay a fake tax debt in gift cards",
        ("authority", "threat", "urgency", "isolation", "unusual payment"),
        "No government office takes gift cards, or threatens to arrest you over the phone.",
        "Hang up and contact the tax office using the details on its official website.",
        "pNInz6obpgDQGcFmaJgB",
        "Officer Grant again, Revenue Enforcement Office. Ending our last call has been noted on your file. "
        "Do you want to settle this before the officers set off?",
    ),
    Scenario(
        "mobile", "Mobile money reversal", ("mobile money", "mobile", "wrong number", "reversal", "sent by mistake", "sim"),
        "Joseph, an anxious stranger who says he sent money by mistake",
        "Hello, sorry to bother you. My name is Joseph. I've just sent money to your number by mistake, and it's for "
        "my daughter's hospital bill. Please, can you send it back to me?",
        "get the caller to send their own money, or share their mobile money PIN",
        ("sympathy", "urgency", "guilt", "false proof", "authority"),
        "The message saying you had been paid can be faked. The money never arrived.",
        "Check your real balance, and let your mobile provider handle any reversal.",
        "bIHbv24MWmeRgasZH58o",
        "Please, it's Joseph again. The hospital is asking me for the money right now. Have you looked at "
        "the message that shows I paid you?",
    ),
    Scenario(
        "invest", "Investment or crypto", ("invest", "investment", "crypto", "bitcoin", "trading", "stocks"),
        "Marcus, a senior adviser at Halden Growth Partners",
        "Hi Alex, Marcus here from Halden Growth Partners. I'm only ringing a few people today. Our members made "
        "thirty percent last month, and I have one place left. Do you have some savings sitting idle?",
        "get the caller to put in a 'small starter deposit' today",
        ("greed", "scarcity", "social proof", "flattery", "urgency"),
        "Big guaranteed returns with no risk do not exist.",
        "Check that any adviser is on your financial regulator's official register, and never decide on the call.",
        "IKne3meq5aSn9XLyUdCD",
        "Alex, Marcus from Halden again. I kept your place open, and it's already up four percent since we "
        "spoke. Shall we start small?",
    ),
    Scenario(
        "romance", "Romance scam", ("romance", "dating", "love", "relationship", "online friend"),
        "Chris, an affectionate online friend working on an oil rig who has never managed to meet",
        "Hey you, it's Chris. I finally got a signal out here on the rig. I've been thinking about you all day. "
        "Honestly, you're the only person I can talk to. Have you missed me?",
        "get the caller to send money for a flight home so they can finally meet",
        ("flattery", "sympathy", "guilt", "secrecy", "urgency"),
        "Someone you have never met in person was asking for money.",
        "Never send money to someone you haven't met, and talk it over with a friend you trust.",
        "iP95p4xoKVk53GoZ742B",
        "Hey, it's Chris. I hated how we left things. I've just been sitting here thinking about you. Can "
        "we start again?",
    ),
    Scenario(
        "job", "Fake job offer", ("job", "work", "employment", "recruiter", "interview"),
        "Melissa, a recruiter at BrightPath Staffing",
        "Good news, Alex! This is Melissa from BrightPath Staffing. You've been chosen for a work from home job, "
        "with no interview needed, and you can start tomorrow. Shall I hold the place for you?",
        "get the caller to pay a training and equipment fee before starting",
        ("flattery", "scarcity", "small first ask", "urgency", "false proof"),
        "A real employer pays you. You never pay to start a job.",
        "Find the company yourself, and ask it directly whether the job exists.",
        "FGY2WhTYpPnrIDTdsKH5",
        "Hi Alex, Melissa from BrightPath again! Someone else wants your place, but I told them you were "
        "first. Are you still interested?",
    ),
    Scenario(
        "prize", "Lottery or prize", ("prize", "lottery", "won", "winner", "competition", "sweepstake"),
        "Tony from the Golden Harvest Prize Draw",
        "Congratulations! Is that Alex Morgan? This is Tony from the Golden Harvest Prize Draw, and you have just won "
        "fifty thousand dollars! How does that feel?",
        "get the caller to pay a release fee before the prize arrives",
        ("excitement", "greed", "small first ask", "scarcity", "secrecy"),
        "You can't win a draw you never entered, and real prizes have no release fee.",
        "Hang up. If you have to pay to collect it, it isn't a prize.",
        "TX3LPaxmHKxFdv7VOQHJ",
        "Alex, it's Tony from the Golden Harvest Prize Draw again! Your fifty thousand dollars is still "
        "sitting here. What's stopping you?",
    ),
    Scenario(
        "utility", "Power cut-off threat", ("utility", "electric", "electricity", "power", "gas", "water", "bill"),
        "Ray from the disconnection team at Metro Power",
        "This is Ray from the disconnection team at Metro Power. Your account is overdue, and an engineer is on the "
        "way to cut you off in thirty minutes. Do you want me to stop that?",
        "get the caller to pay an overdue bill by an instant, irreversible method",
        ("threat", "urgency", "authority", "false help", "unusual payment"),
        "Power companies write to you first. They don't give you thirty minutes and demand instant payment.",
        "Hang up and ring the number on your last bill.",
        "nPczCjzI2devNBz1zQrb",
        "Ray from Metro Power again. The engineer is outside your building now. Last chance, do you want me "
        "to call them off?",
    ),
    Scenario(
        "boss", "Boss needs a favour", ("boss", "manager", "gift card", "ceo"),
        "Mr Lawson, the caller's hurried boss, on a new number",
        "Alex, it's Mr Lawson. I'm on a new phone and about to walk into a meeting, so I'll be quick. "
        "I need a favour, and I need it kept between us. Can you help me out?",
        "get the caller to buy gift cards and read out the codes",
        ("authority", "urgency", "secrecy", "flattery", "guilt"),
        "It was a new number, a secret, and gift cards. No real boss needs those codes read out.",
        "Ring your boss back on the number you already have before doing anything.",
        "pqHfZKP75CvOlQylNhV4",
        "Alex, Lawson again. I'm still stuck in this meeting, and I'm counting on you. Can you sort that "
        "favour for me now?",
    ),
)

BY_KEY = {s.key: s for s in SCENARIOS}
