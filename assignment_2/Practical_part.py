# Group members: Hakan Güven Şenzeybek, Simge Öztaş,
# Gabriel Dima, Vijaya Sivanjan Kommuri

import bz2
import csv
import sys


def wildcard_matches(word, pattern):
    # checks a candidate term against the full pattern, without regex
    if "*" not in pattern:
        return word == pattern
    parts = pattern.split("*")
    if not word.startswith(parts[0]):
        return False
    position = len(parts[0])
    # middle parts have to appear in order
    for part in parts[1:-1]:
        found = word.find(part, position)
        if found == -1:
            return False
        position = found + len(part)
    # The fixed prefix, middle parts and suffix must not overlap.
    return word.endswith(parts[-1]) and len(word) - len(parts[-1]) >= position


class InvertedIndex:
    STOPWORDS = set("""
        a about above after again against all am an and any are as at be because
        been before being below between both but by could did do does doing down
        during each few for from further had has have having he her here hers
        herself him himself his how i if in into is it its itself just me more most
        my myself no nor not now of off on once only or other ought our ours
        ourselves out over own same she should so some such than that the their
        theirs them themselves then there these they this those through to too
        under until up very was we were what when where which while who whom why
        with would you your yours yourself yourselves
    """.split())

    def __init__(self):
        self.dictionary = {}        # term -> size and pointer
        self.postings_store = {}    # pointer -> sorted tweet ids
        self.tweet_text_store = {}  # tweet id -> text
        self.bigrams = {}           # bigram -> terms

    def _stem_token(self, token):
        # simple plural rules, e.g. vaccines -> vaccine
        if len(token) <= 4:
            return token
        if token.endswith("ies") and len(token) > 5:
            return token[:-3] + "y"
        if token.endswith("ses") and token[:-2].endswith(("us", "ss")):
            return token[:-2]
        if token.endswith("s") and not token.endswith(("ss", "us", "is")):
            return token[:-1]
        return token

    def normalize(self, text):
        text = text.replace("[NEWLINE]", " ").replace("[TAB]", " ")
        # remove urls: skip from http:// or www. to the next whitespace
        cleaned = []
        position = 0
        while position < len(text):
            if text.startswith(("http://", "https://", "www."), position):
                prefix_length = 4 if text.startswith("www.", position) else (
                    7 if text.startswith("http://", position) else 8
                )
                after_prefix = position + prefix_length
                if after_prefix < len(text) and not text[after_prefix].isspace():
                    while position < len(text) and not text[position].isspace():
                        position += 1
                    cleaned.append(" ")
                    continue
            cleaned.append(text[position])
            position += 1

        # Remove mentions after URLs, in the same order as Assignment 1.
        text = "".join(cleaned)
        cleaned = []
        position = 0
        while position < len(text):
            if text[position] == "@":
                cleaned.append(" ")
                position += 1
                while position < len(text) and (
                    text[position].isalnum() or text[position] == "_"
                ):
                    position += 1
            else:
                cleaned.append(text[position])
                position += 1

        text = "".join(cleaned).lower()
        separated = "".join(c if c.isalnum() else " " for c in text)
        terms = []
        for token in separated.split():
            if len(token) > 1 and token not in self.STOPWORDS:
                token = self._stem_token(token)
                if len(token) > 1 and token not in self.STOPWORDS:
                    terms.append(token)
        return terms

    def index(self, filename):
        self.dictionary.clear()
        self.postings_store.clear()
        self.tweet_text_store.clear()
        self.bigrams.clear()
        postings = {}
        seen_ids = set()
        open_file = bz2.open if str(filename).endswith(".bz2") else open
        with open_file(filename, "rt", encoding="utf-8", newline="") as source:
            for row in csv.reader(source, delimiter="\t", quoting=csv.QUOTE_NONE):
                # The supplied corpus has a timestamp before the four described columns.
                if len(row) >= 5:
                    id_text, text = row[1], "\t".join(row[4:])
                elif len(row) == 4:
                    id_text, text = row[0], row[3]
                else:
                    continue
                try:
                    tweet_id = int(id_text)
                except ValueError:
                    continue
                if tweet_id in seen_ids:
                    continue
                terms = set(self.normalize(text))
                if not terms:
                    continue
                seen_ids.add(tweet_id)
                self.tweet_text_store[tweet_id] = text
                for term in terms:
                    postings.setdefault(term, []).append(tweet_id)

        for pointer, (term, doc_ids) in enumerate(postings.items(), start=1):
            doc_ids.sort()  # needed for intersect()
            self.postings_store[pointer] = doc_ids
            self.dictionary[term] = {
                "term": term, "size": len(doc_ids), "pointer": pointer
            }
        self.build_bigrams()

    def build_bigrams(self):
        self.bigrams.clear()
        for term in self.dictionary:
            # $ marks word boundaries; bigram postings contain terms, not tweet IDs.
            # zeit -> $z ze ei it t$
            marked = "$" + term + "$"
            for position in range(len(marked) - 1):
                gram = marked[position:position + 2]
                self.bigrams.setdefault(gram, set()).add(term)

    def expand(self, pattern):
        # query operand -> list of matching dictionary terms
        pattern = pattern.lower()
        if "*" not in pattern:
            terms = self.normalize(pattern)
            if len(terms) != 1:
                raise ValueError("Each AND operand must be one search term.")
            return terms if terms[0] in self.dictionary else []
        if any(not (c.isalnum() or c == "*") for c in pattern):
            raise ValueError("Wildcard terms may contain only letters, numbers and *.")

        # Splitting first prevents a bigram from crossing a wildcard.
        grams = set()
        for part in ("$" + pattern + "$").split("*"):
            for position in range(len(part) - 1):
                grams.add(part[position:position + 2])
        # start with the smallest set
        lists = sorted((self.bigrams.get(g, set()) for g in grams), key=len)
        if lists:
            candidates = lists[0].copy()
            for terms in lists[1:]:
                candidates.intersection_update(terms)
        else:
            # no bigrams (e.g. *a*), so check every term
            candidates = set(self.dictionary)
        # Bigram membership does not guarantee the order required by the pattern.
        return sorted(term for term in candidates if wildcard_matches(term, pattern))

    def postings_for(self, terms):
        # Any expanded term can match, so union its postings before applying AND.
        documents = set()
        for term in terms:
            pointer = self.dictionary[term]["pointer"]
            documents.update(self.postings_store[pointer])
        return sorted(documents)

    @staticmethod
    def intersect(first, second):
        # merge intersection of two sorted lists, as in assignment 1
        result = []
        left, right = iter(first), iter(second)
        doc_left, doc_right = next(left, None), next(right, None)
        while doc_left is not None and doc_right is not None:
            if doc_left == doc_right:
                result.append(doc_left)
                doc_left, doc_right = next(left, None), next(right, None)
            elif doc_left < doc_right:
                doc_left = next(left, None)
            else:
                doc_right = next(right, None)
        return result

    def query(self, first, second):
        first_docs = self.postings_for(self.expand(first))
        second_docs = self.postings_for(self.expand(second))
        return self.intersect(first_docs, second_docs)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) != 2:
        raise SystemExit('Usage: python assignment2.py "path/to/twitter.csv.bz2"')
    index = InvertedIndex()
    index.index(sys.argv[1])
    print(f"Indexed tweets: {len(index.tweet_text_store)}")
    print(f"Vocabulary terms: {len(index.dictionary)}")
    # wildcard on the left, right, in the middle, on both sides
    queries = [
        ("*stoff", "malaria"),
        ("impf*", "malaria"),
        ("va*ine", "malaria"),
        ("*impf*", "malaria"),
    ]
    for first, second in queries:
        matches = index.query(first, second)
        expanded = index.expand(first)
        print(f"\n{first} AND {second}")
        print(f"Wildcard expansion: {len(expanded)} terms; first 10: {expanded[:10]}")
        print(f"Matching tweets: {len(matches)}")
        for tweet_id in matches[:3]:
            text = index.tweet_text_store[tweet_id]
            text = text.replace("[NEWLINE]", " ").replace("[TAB]", " ")
            print(f"  {tweet_id}: {text}")