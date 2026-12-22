import math
import random
from statistics import median

from .schemas import Draw

# All 300 words that can be drawn
WORDS = (
    "apple", "astronaut", "balloon", "banana", "basketball", "bathtub", "beach",
    "bee", "bicycle", "birdhouse", "book", "bridge", "butterfly", "cactus", "cake",
    "camera", "castle", "cat", "chair", "cheese", "clock", "cloud", "coffee",
    "compass", "crab", "crown", "dinosaur", "dog", "dolphin", "dragon", "drum",
    "duck", "elephant", "envelope", "feather", "firetruck", "fish", "flower",
    "football", "frog", "giraffe", "guitar", "hamburger", "hammer", "helicopter",
    "hippo", "house", "ice cream", "island", "jellyfish", "kite", "ladder",
    "lighthouse", "lion", "lobster", "map", "mermaid", "moon", "mountain",
    "mushroom", "octopus", "owl", "panda", "parrot", "penguin", "piano", "pizza",
    "pumpkin", "rabbit", "rainbow", "robot", "rocket", "sandcastle", "scissors",
    "shark", "ship", "skateboard", "snail", "snowman", "spider", "strawberry",
    "submarine", "sunflower", "sword", "telescope", "tent", "tiger", "toaster",
    "train", "tree", "trophy", "turtle", "umbrella", "volcano", "watermelon",
    "whale", "windmill", "zebra",
    "airplane", "ambulance", "anchor", "apron", "backpack", "bandage", "beanie", "belt",
    "binoculars", "blanket", "bottle", "bowl", "bucket", "button", "calculator", "calendar",
    "candle", "can opener", "car keys", "carpet", "cart", "ceiling fan", "chain", "chessboard",
    "chopsticks", "clipboard", "coat", "comb", "corkscrew", "curtain", "desk", "door",
    "doormat", "drawer", "trombone", "easel", "fan", "flashlight", "fork", "frying pan",
    "glasses", "globe", "glove", "hanger", "hat", "headphones", "helmet", "hose",
    "hourglass", "iron", "kettle", "keyboard", "lamp", "laptop", "lock", "magnet",
    "mailbox", "microphone", "mirror", "mop", "mug", "necklace", "notebook", "oven",
    "paintbrush", "pencil", "phone", "pillow", "plate", "plug", "purse", "radio",
    "remote control", "ring", "ruler", "safety pin", "sandal", "scarf", "screwdriver", "shoe",
    "sink", "soap", "sock", "spoon", "stapler", "stove", "suitcase", "table",
    "teapot", "stethoscope", "television", "thermometer", "toothbrush", "toothpaste", "towel", "trash can",
    "wallet", "watch", "watering can", "window", "alligator", "ant", "bat", "bear",
    "beaver", "camel", "chameleon", "cheetah", "chicken", "chimpanzee", "cow", "deer",
    "donkey", "eagle", "fox", "goat", "goose", "hedgehog", "horse", "kangaroo",
    "koala", "leopard", "lizard", "monkey", "mosquito", "mouse", "ostrich", "otter",
    "peacock", "pig", "raccoon", "rhinoceros", "rooster", "seahorse", "seal", "sheep",
    "skunk", "snake", "squid", "wolf", "avocado", "bacon", "bread", "broccoli",
    "burrito", "carrot", "cherry", "chocolate", "coconut", "cookie", "corn", "croissant",
    "cupcake", "donut", "egg", "grapes", "hot dog", "lemon", "lettuce", "noodles",
    "onion", "orange", "pancakes", "pear", "pineapple", "popcorn", "pretzel", "rice",
    "sandwich", "soup", "sushi", "taco", "tomato", "waffle", "water fountain", "barn",
    "cave", "desert", "forest", "garden", "igloo", "jungle", "lake", "ferris wheel",
    "ocean", "park", "pyramid", "river", "school", "skyscraper", "snowflake", "star",
    "waterfall", "wheelbarrow", "bus", "canoe", "car", "motorcycle", "sailboat", "tractor",
    "traffic light", "roller coaster",
)


def word_options(excluded: set[str]) -> tuple[str, str]:
    # Pick two words that haven't been offered in this game
    first, second = random.sample([word for word in WORDS if word not in excluded], 2)
    return first, second


def ink_cost(action: Draw, multiplier: float) -> float:
    # Charge based on segment length
    distance = math.hypot(action.end.x - action.start.x, action.end.y - action.start.y)
    # A single dot still costs ink
    return max(1.0, distance) * multiplier


def remaining_seconds(deadline: float, now: float) -> int:
    return max(0, math.floor(deadline - now))


def guesser_score(seconds: int) -> int:
    return 5 * seconds


def artist_score(times: list[int], player_count: int) -> int:
    # Use the median time left from all correct guesses
    # Halve artist points in a two-player game to avoid an automatic tie
    multiplier = 2.5 if player_count == 2 else 5
    return math.floor(multiplier * median(times) + 0.5) if times else 0


def normalize(text: str) -> str:
    return text.strip().casefold()


def levenshtein(left: str, right: str) -> int:
    # Minimum number of edits needed to turn one word into the other
    prior = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        row = [i]
        for j, b in enumerate(right, 1):
            row.append(min(row[-1] + 1, prior[j] + 1, prior[j - 1] + (a != b)))
        prior = row
    return prior[-1]
