"""Rank retrieved passages using dense similarity and corpus-local lexical evidence."""
import math
import re
from collections import Counter

STOP = set("a an the to is are be under of what which can does do for in and or on with at by as my me i how insurance policy insured wording wordings cover coverage air travel than that this from it".split())


def terms(text):
    return [word for word in re.findall(r"[a-z0-9]+",text.lower()) if word not in STOP]


def product_revisions(question,names):
    words=set(terms(question))
    # "Domestic servant" describes a person in a home or motor clause.
    if not re.search(r"\bdomestic\b(?!\s+(?:servants?|workers?|employees?|staff|help)\b)", question, re.I):
        words.discard("domestic")
    if "car" in words:
        words.add("motor")
    if "household" in words:
        words.add("home")
    matched=[]
    for rev,name in names.items():
        label=set(terms(name.rsplit("/",1)[-1].rsplit(".",1)[0]))
        # The UBL publisher uses a generic schedule filename for its international travel wording.
        if "scheduleex" in label:
            label.add("international")
        if label and label & words:
            matched.append((len(label & words),rev))
    return [rev for _,rev in sorted(matched, key=lambda item:item[0],reverse=True)[:4]]


def order(question,candidates,groups,k):
    unique={p["id"]:p for p in candidates}
    if not unique:
        return []
    passages=list(unique.values())
    query=set(terms(question))
    documents=[Counter(terms(p["text"])) for p in passages]
    frequency=Counter(t for counts in documents for t in counts if t in query)
    avg_length=sum(c.total() for c in documents)/len(documents) or 1
    scores=[]
    for counts in documents:
        score=0
        for t in query & counts.keys():
            idf=math.log1p((len(documents)-frequency[t]+.5)/(frequency[t]+.5))
            score+=idf*counts[t]*2.2/(counts[t]+1.2*(.25+.75*counts.total()/avg_length))
        scores.append(score)
    peak=max(scores) or 1
    # Score the label of a definition or territorial clause separately from incidental mentions.
    heading_terms = {w.rstrip("s") for w in query}
    geographic = bool(query & {"territory","territorial","geographical","geographic"})
    definition = re.search(r"\b(?:who (?:are|is)|define|definition of|meaning of)\b",question,re.I)
    heading_scores = [0.0]*len(passages)
    if geographic or definition:
        for i,p in enumerate(passages):
            text=" ".join(p["text"].lower().split())
            if geographic and re.search(r"\b(?:geograph(?:ic|ical)(?: scope| coverage| limits?)|territorial limits?)\s*[:–-]",text):
                heading_scores[i]=1.0
            if definition:
                for m in re.finditer(r"\b(?:shall mean|means|is defined as)\b",text):
                    label=re.findall(r"[a-z0-9]+",text[:m.start()])[-4:]
                    matched={w.rstrip("s") for w in label} & heading_terms
                    if len(matched)>=2:
                        heading_scores[i]=1.0
    locality=[0.0]*len(passages)
    if len(groups)>1:
        # Policy names identify the comparison sides. Within each side prefer
        # a clause where the requested attributes occur together.
        labels={w for p in passages if p["revision"] in groups for w in terms(p.get("source",""))}
        def singular(w):
            return w[:-1] if len(w)>3 and w.endswith("s") and not w.endswith(("ss","us","is")) else w
        focus={singular(w) for w in query-labels-{"compare","between","international","difference"}}
        if focus:
            for i,p in enumerate(passages):
                words=[singular(w) for w in terms(p["text"])]
                locality[i]=max((len(focus.intersection(words[j:j+16])) for j in range(0,len(words),8)),default=0)/len(focus)
    ranked=sorted(range(len(passages)),key=lambda i:passages[i]["score"]+.20*scores[i]/peak+
                  (.10 if passages[i]["revision"] in groups else 0)+.35*locality[i]+.45*heading_scores[i],reverse=True)
    result=[passages[i] for i in ranked]
    if len(groups)>1:
        anchors=[next((p for p in result if p["revision"]==rev),None) for rev in groups]
        result=list({p["id"]:p for p in anchors+result if p is not None}.values())
    return result[:k]

