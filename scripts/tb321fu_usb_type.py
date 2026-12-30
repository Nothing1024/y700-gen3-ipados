# SPDX-License-Identifier: BSD-2-Clause-Patent
"""One or three public QueryType exchanges on a single verified USB connection.
No pairing, session, service launch, device information or file access.
"""
import plistlib
import socket
import struct
import time

SERIAL='TB321FU'
APPLE=(0x05ac,0x12ab)
BOOTLOADER=(0x18d1,0xd00d)
MOBILE='com.apple.mobile.lockdown'

def identity(node):
    return node.get('idVendor'),node.get('idProduct')

def serial(node):
    a=node.get('USB Serial Number') or node.get('kUSBSerialNumberString')
    b=node.get('kUSBSerialNumberString') or a
    return a if a==b and isinstance(a,str) and 1<=len(a)<=96 else None

def exact(s,n):
    reply=bytearray()
    deadline=time.monotonic()+2
    while len(reply)<n:
        remain=deadline-time.monotonic()
        if remain<=0:raise TimeoutError('short response')
        s.settimeout(remain)
        part=s.recv(n-len(reply))
        if not part:raise ValueError('short response')
        reply.extend(part)
    return bytes(reply)

def call(s,payload):
    d=plistlib.dumps(dict(payload,ClientVersionString='1',ProgName='tb321fu-usb',
                         kLibUSBMuxVersion=3))
    s.sendall(struct.pack('<4I',16+len(d),1,8,1)+d)
    size,v,k,t=struct.unpack('<4I',exact(s,16))
    if (v,k,t)!=(1,8,1) or not 16<size<=1024*1024:raise ValueError('multiplexer header')
    answer=plistlib.loads(exact(s,size-16))
    if type(answer) is not dict:raise ValueError('multiplexer type')
    return answer

def mux_socket():
    s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    try:
        s.settimeout(2)
        s.connect('/var/run/usbmuxd')
        return s
    except BaseException:
        s.close()
        raise

class Route:
    """Follow the verified Android and fastboot serial to the same USB port."""
    def __init__(self,node,selection):
        if selection!=SERIAL or serial(node)!=SERIAL or node.get('idVendor')!=0x17ef:
            raise ValueError('expected TB321FU on the Android USB port')
        self.port=node.get('locationID')
        if type(self.port) is not int or not self.port:raise ValueError('missing location')
        self.phase=0
        self.sent=False
        self.name=None
        self.address=None
    def seen(self,node):
        if self.sent or self.phase<0:return
        if node is None:
            if self.phase==2:self.phase=-1
            return
        if node.get('locationID')!=self.port:
            self.phase=-1
            return
        pair=identity(node)
        if self.phase==0 and pair[0]==0x17ef and serial(node)==SERIAL:return
        if self.phase<=1 and pair==BOOTLOADER and serial(node)==SERIAL:
            self.phase=1
            return
        if self.phase in (1,2) and pair==APPLE and node.get('USB Product Name')=='iPad' and node.get('USBSpeed')==3:
            name=serial(node)
            address=node.get('USB Address')
            if name and type(address) is int and 1<=address<128 and (self.phase==1 or (name,address)==(self.name,self.address)):
                self.phase,self.name,self.address=2,name,address
                return
        self.phase=-1
    def match(self,listed):
        if self.phase!=2 or self.sent:return None
        if type(listed) is not list:return None
        matches=[]
        for item in listed:
            if type(item) is not dict:continue
            p=item.get('Properties')
            if type(p) is not dict or p.get('LocationID')!=self.port:continue
            if p.get('ConnectionType')!='USB' or p.get('ProductID')!=APPLE[1] or p.get('SerialNumber')!=self.name:
                return None
            ident=item.get('DeviceID')
            if type(ident) is not int or not 0<ident<2**32 or ident!=p.get('DeviceID',ident):return None
            matches.append(ident)
        if len(matches)!=1:return None
        return matches[0]
    def ask(self,attached,mux=mux_socket,*,series=None):
        # Only the named stability trial requests a fixed number of extra
        # exchanges. No reconnect, retries or changes to the request body.
        if series is not None and (type(series) is not list or series):
            raise ValueError('expected an empty timing list')
        if self.phase!=2 or self.sent:return 'unverified'
        with mux() as s:
            device=self.match(call(s,{'MessageType':'ListDevices'}).get('DeviceList'))
        if device is None:return 'unverified'
        nodes=[x for x in attached() if x.get('locationID')==self.port]
        if len(nodes)!=1:return 'unverified'
        self.seen(nodes[0])
        if self.phase!=2:return 'unverified'
        self.sent=True
        with mux() as s:
            result=call(s,{'MessageType':'Connect','DeviceID':device,'PortNumber':socket.htons(62078)})
            if result.get('MessageType')!='Result' or type(result.get('Number')) is not int or result['Number']!=0:
                return 'unavailable'
            d=plistlib.dumps({'Request':'QueryType','Label':'tb321fu-usb'})
            query=struct.pack('>I',len(d))+d
            start=time.monotonic_ns()
            for index in range(3 if series is not None else 1):
                if index:
                    time.sleep(4)
                    entries=[n for n in attached() if n.get('locationID')==self.port]
                    if (len(entries)!=1 or identity(entries[0])!=APPLE or
                        serial(entries[0])!=self.name or entries[0].get('USB Address')!=self.address or
                        entries[0].get('USB Product Name')!='iPad' or entries[0].get('USBSpeed')!=3):
                        return 'unverified'
                sent=time.monotonic_ns()
                s.settimeout(2)
                s.sendall(query)
                length=struct.unpack('>I',exact(s,4))[0]
                if not 0<length<=8192:return 'invalid'
                reply=plistlib.loads(exact(s,length))
                if type(reply) is not dict or 'Error' in reply:return 'invalid'
                if reply.get('Request')!='QueryType' or reply.get('Type')!=MOBILE:return 'invalid'
                if series is not None:
                    series.append(dict(sent_us=(sent-start)//1000,reply_us=(time.monotonic_ns()-start)//1000))
            return MOBILE

