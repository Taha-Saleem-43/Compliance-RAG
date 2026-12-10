"""Rank retrieved passages using dense similarity and corpus-local lexical evidence."""
import math
import re
from collections import Counter

STOP = set("a an the to is are be under of what which can does do for in and or on with at by as my me i how than that this from it".split())


def terms(text):
    return [word for word in re.findall(r"[a-z0-9]+",text.lower()) if word not in STOP]


def product_revisions(question,names):
    words=set(terms(question))
    labels={rev:set(terms(name.rsplit("/",1)[-1].rsplit(".",1)[0])) for rev,name in names.items()}
    frequency=Counter(word for label in labels.values() for word in label)
    matched=[]
    for rev,label in labels.items():
        distinctive={word for word in label & words if frequency[word]==1}
        if distinctive:
            matched.append((len(distinctive),rev))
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
    ranked=sorted(range(len(passages)),key=lambda i:passages[i]["score"]+.20*scores[i]/peak+
                  (.10 if passages[i]["revision"] in groups else 0),reverse=True)
    result=[passages[i] for i in ranked]
    if len(groups)>1:
        anchors=[next((p for p in result if p["revision"]==rev),None) for rev in groups]
        result=list({p["id"]:p for p in anchors+result if p is not None}.values())
    return result[:k]

