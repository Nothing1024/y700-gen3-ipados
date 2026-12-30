// SPDX-License-Identifier: BSD-2-Clause-Patent
// Read-only relation check over one immutable property snapshot.
// The adapter must authenticate the source and validate identities, status,
// apertures and handle uniqueness over the whole tree first. Do not combine
// properties from multiple snapshots. A match applies to metadata only.
#pragma once
#include "Tb321fuVideoDescription.h"

namespace tb_video_resolver {
using namespace tb_video_description;
using Byte=unsigned char;
constexpr unsigned edgeCount=sizeof(references)/sizeof(references[0]);
static_assert(edgeCount==32 && nodes==18 && sizeof(unsigned)==4);
enum Extra : unsigned { Pixel=nodes, Stream, Parent, MaxRole };
enum class Encoding : Byte { Fdt, Adt };

struct Bytes {
    const Byte *data;
    unsigned size;
    bool valid() const {return data && size<=512;}
    bool emptyFlag() const {return valid() && !size;}
    bool missing() const {return !data && !size;}
    bool equals(const char *text) const {
        if (!valid()) return false;
        unsigned i=0;
        for (;i<size && text[i];++i) if (data[i]!=Byte(text[i])) return false;
        return i+1==size && !data[i];
    }
    unsigned word(unsigned index,Encoding encoding) const {
        if (!valid() || (size&3) || index>=size/4) return ~0u;
        const Byte *p=data+index*4;
        if (encoding==Encoding::Adt)
            return p[0]|(unsigned(p[1])<<8)|(unsigned(p[2])<<16)|(unsigned(p[3])<<24);
        return p[3]|(unsigned(p[2])<<8)|(unsigned(p[1])<<16)|(unsigned(p[0])<<24);
    }
    unsigned scalar(Encoding encoding) const {return size==4?word(0,encoding):~0u;}
};
// {nullptr,0} = absent, {nullptr,1} = failed read. A present flag needs
// a non-null pointer even with zero bytes. Every property is borrowed.
using Lookup=Bytes(*)(const void *,unsigned,const char *);
struct Snapshot {
    const void *data;
    Lookup lookup;
    unsigned identities;
    Encoding encoding;
    Bytes get(unsigned role,const char *key) const {return lookup(data,role,key);}
};
struct Result {
    // The low bit represents references[0]. Missing conditions can overlap.
    unsigned noOwner,noProvider,badWidth,badTuple,matched;
    // Per component, all required outgoing references and their ancestors
    // are accounted for. Leaf providers have no outgoing references.
    unsigned complete;
};

inline const char *widthKey(Kind k) {
    switch (k) {
        case Kind::clocks:return "#clock-cells";
        case Kind::resets:return "#reset-cells";
        case Kind::iommus:return "#iommu-cells";
        case Kind::interconnects:return "#interconnect-cells";
        case Kind::interrupts:return "#interrupt-cells";
        default:return nullptr;
    }
}

inline bool stringPart(Bytes names,unsigned &offset,const char *label,bool pair,bool sink) {
    if (!names.valid()) return false;
    unsigned pos=0;
    while (label[pos] && !(pair && label[pos]==' ')) {
        if (offset>=names.size || names.data[offset++]!=Byte(label[pos++])) return false;
    }
    if (pair) {
        const char *suffix=sink?" sink":" source";
        unsigned i=0;
        while (suffix[i]) {if (label[pos++]!=suffix[i++]) return false;}
        if (label[pos]) return false;
    }
    return offset<names.size && names.data[offset++]==0;
}

// Clocks, resets and paired interconnect endpoints are ordered tuples. Never
// skip over an unknown provider width to report a subsequent tuple as valid.
inline bool group(const Snapshot &s,const Reference &target,const unsigned *handles,unsigned usable) {
    const bool paths=target.kind==Kind::interconnects,clocks=target.kind==Kind::clocks;
    const bool named=target.owner==Component::video || target.owner==Component::videocc;
    const unsigned owner=unsigned(target.owner);
    Bytes values=s.get(owner,paths?"interconnects":clocks?"clocks":"resets");
    Bytes names=s.get(owner,paths?"interconnect-names":clocks?"clock-names":"reset-names");
    if (!values.valid() || (values.size&3) || (!named && !names.missing())) return false;
    unsigned pos=0,namePos=0,items=0,pairStart=0;
    for (unsigned i=0;i<edgeCount;++i) {
        const auto &r=references[i];
        if (r.owner!=target.owner || r.kind!=target.kind) continue;
        const bool sink=paths && (items&1);
        if (sink) namePos=pairStart;
        else pairStart=namePos;
        if (!(usable&(1u<<i)) || (named && !stringPart(names,namePos,r.label,paths,sink)) ||
            values.word(pos++,s.encoding)!=handles[unsigned(r.provider)]) return false;
        for (unsigned n=0;n<r.count;++n)
            if (values.word(pos++,s.encoding)!=r.args[n]) return false;
        ++items;
    }
    return items && (!paths || !(items&1)) && pos*4==values.size && namePos==names.size;
}

inline bool single(const Snapshot &s,const Reference &r,unsigned handle) {
    const unsigned owner=unsigned(r.owner);
    if (r.kind==Kind::supply || r.kind==Kind::memory)
        return s.get(owner,r.label).scalar(s.encoding)==handle;
    Bytes values{};
    unsigned start=0;
    if (r.kind==Kind::interrupts) {
        Bytes parent=s.get(owner,"interrupt-parent");
        if (parent.missing() && s.encoding==Encoding::Fdt) parent=s.get(Parent,"interrupt-parent");
        if (parent.scalar(s.encoding)!=handle) return false;
        values=s.get(owner,"interrupts");
    } else if (r.kind==Kind::iommus) {
        const auto label=Bytes{reinterpret_cast<const Byte *>(r.label),sizeof(r.label)};
        unsigned pos=0;
        const bool pixel=stringPart(label,pos,"non_secure_pixel_cb",false,false);
        if (!pixel) {
            pos=0;
            if (!stringPart(label,pos,"non_secure_cb",false,false)) return false;
        }
        const unsigned child=pixel?Pixel:Stream;
        const auto status=s.get(child,"status");
        if ((!status.missing() && !status.equals("okay") && !status.equals("ok")) ||
            !s.get(child,"compatible").equals(child==Pixel?"qcom,vidc,cb-ns-pxl":"qcom,vidc,cb-ns") ||
            !s.get(child,"dma-coherent").emptyFlag() ||
            !s.get(child,"qcom,secure-context-bank").missing()) return false;
        values=s.get(child,"iommus");
        if (values.word(start++,s.encoding)!=handle) return false;
    } else return false;
    if (!values.valid() || values.size!=4u*(start+r.count)) return false;
    for (unsigned i=0;i<r.count;++i)
        if (values.word(start+i,s.encoding)!=r.args[i]) return false;
    return true;
}

// Failure invalidates the entire result. Incomplete snapshots otherwise
// distinguish missing consumers, providers and malformed references.
inline bool resolve(const Snapshot &s,Result &out) {
    out={};
    constexpr unsigned all=(1u<<nodes)-1;
    if (!s.lookup || !s.data || (s.identities&~all) || !s.identities ||
        (s.encoding!=Encoding::Fdt && s.encoding!=Encoding::Adt)) return false;
    unsigned handles[nodes]{};
    for (unsigned i=0;i<nodes;++i) {
        if (!(s.identities&(1u<<i))) continue;
        const unsigned h=s.get(i,"phandle").scalar(s.encoding);
        if (!h || h==~0u || (s.encoding==Encoding::Adt && s.get(i,"AAPL,phandle").scalar(s.encoding)!=h))
            return false;
        for (unsigned j=0;j<i;++j) if (handles[j]==h) return false;
        handles[i]=h;
    }
    for (unsigned i=0;i<edgeCount;++i) {
        const auto &r=references[i];
        const unsigned mask=1u<<i;
        if (!(s.identities&bit(r.owner))) out.noOwner|=mask;
        if (!(s.identities&bit(r.provider))) out.noProvider|=mask;
        else if (auto key=widthKey(r.kind))
            if (s.get(unsigned(r.provider),key).scalar(s.encoding)!=r.count) out.badWidth|=mask;
    }
    unsigned incomplete=all&~s.identities;
    const unsigned usable=~(out.noOwner|out.noProvider|out.badWidth);
    for (unsigned i=0;i<edgeCount;++i) {
        const auto &r=references[i];
        const unsigned mask=1u<<i;
        if (usable&mask) {
            const bool sequence=r.kind==Kind::clocks || r.kind==Kind::resets || r.kind==Kind::interconnects;
            if (sequence?group(s,r,handles,usable):single(s,r,handles[unsigned(r.provider)]))
                out.matched|=mask;
            else out.badTuple|=mask;
        }
        if (!(out.matched&mask)) incomplete|=bit(r.owner);
    }
    for (unsigned i=0;i<nodes;++i) {
        const auto role=Component(i);
        if (!((dependencies(role)|bit(role))&incomplete)) out.complete|=bit(role);
    }
    return true;
}
}
