// SPDX-License-Identifier: BSD-2-Clause-Patent
// Include only after the IOKit headers and Tb321fuBtPassive.h.
// Search existing symbols and matched IOService instances only. The input is
// a fixed table index. Caller-visible results never contain object pointers.
struct BtPassivePort {
    tb_bt_passive::Finding inspect(unsigned index)const{
        using namespace tb_bt_passive;
        if(index>=count)return Finding::invalid;
        const char *name=names[index];
        const OSSymbol *symbol=OSSymbol::existingSymbolForCString(name);
        if(!symbol)return Finding::noSymbol;
        const bool exists=OSMetaClass::getMetaClassWithName(symbol)!=nullptr;
        symbol->release();
        if(!exists)return Finding::noClass;
        OSDictionary *match=IOService::serviceMatching(name);
        if(!match)return Finding::invalid;
        OSIterator *it=IOService::getMatchingServices(match);
        match->release();
        // A null iterator is ambiguous. Never count it as verified absence.
        if(!it)return Finding::noIterator;
        Finding state=Finding::empty;
        for(unsigned n=0;n<2;++n){
            if(!it->isValid()){state=Finding::invalid;break;}
            OSObject *obj=it->getNextObject();
            if(!obj)break;
            auto *service=OSDynamicCast(IOService,obj);
            if(!service || service->isInactive() || !service->metaCast(name)){
                state=Finding::invalid;break;
            }
            state=n?Finding::many:Finding::one;
        }
        if(!it->isValid())state=Finding::invalid;
        it->release();
        return state;
    }
};
