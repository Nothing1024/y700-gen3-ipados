#!/usr/bin/env python3
"""Observe the Y700 USB port. Optional bounded QueryType only, never pair."""
import plistlib,subprocess,sys,json,os,time
def records():
 raw=subprocess.run(['/usr/sbin/ioreg','-p','IOUSB','-a','-l'],capture_output=True,check=True,timeout=10).stdout
 def descend(items):
  if isinstance(items,dict):items=[items]
  for d in items:
   if d.get('locationID') and 'idVendor' in d:
    yield d
   yield from descend(d.get('IORegistryEntryChildren',[]))
 return list(descend(plistlib.loads(raw)))
def own():
 nodes=[n for n in records() if n.get('USB Serial Number')=='TB321FU' or n.get('kUSBSerialNumberString')=='TB321FU']
 return nodes[0] if len(nodes)==1 else None
def brief(n):
 if not n:return None
 return {k:n.get(k) for k in ('locationID','idVendor','idProduct','bDeviceClass','USB Product Name','USBSpeed','USB Address','bNumConfigurations','bcdUSB','bConfigurationValue') if k in n}

import socket,struct
def mux_present(port,pid):
    data=plistlib.dumps(dict(MessageType='ListDevices',ClientVersionString='1',
                       ProgName='tb321fu-observe',kLibUSBMuxVersion=3))
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
        s.settimeout(1)
        s.connect('/var/run/usbmuxd')
        s.sendall(struct.pack('<4I',len(data)+16,1,8,1)+data)
        with s.makefile('rb') as reply:
            n,v,k,t=struct.unpack('<4I',reply.read(16))
            if not (16<n<=1024*1024 and v==1 and k==8 and t==1):return None
            records=plistlib.loads(reply.read(n-16)).get('DeviceList',[])
    matches=[d['Properties'] for d in records if d.get('Properties',{}).get('LocationID')==port
             and d['Properties'].get('ProductID')==pid and d['Properties'].get('ConnectionType')=='USB']
    return matches[0].get('ConnectionSpeed') if len(matches)==1 else None

def apple_details(port,pid):
    raw=subprocess.run(['/usr/sbin/ioreg','-a','-l','-r','-c','IOUSBHostDevice','-p','IOService'],
                      timeout=3,capture_output=True,check=True).stdout
    matches=[r for r in plistlib.loads(raw) if r.get('locationID')==port and r.get('idVendor')==0x05ac
             and r.get('idProduct')==pid]
    if len(matches)!=1:return {}
    desc={}
    for dev in matches[0].get('IORegistryEntryChildren',[]):
        if dev.get('IOObjectClass')=='AppleUSBHostiOSDevice':desc['host_ios']=True
        if dev.get('IOObjectClass')=='IOUSBHostInterface':
            iface=[dev.get(k) for k in ('bInterfaceClass','bInterfaceSubClass','bInterfaceProtocol','bNumEndpoints')]
            if iface==[255,254,2,2]:desc['interface']=iface
    desc['usbmuxd_speed']=mux_present(port,pid)
    return desc

def main():
 from pathlib import Path
 import argparse
 ap=argparse.ArgumentParser(description=__doc__)
 ap.add_argument('image',type=Path)
 ap.add_argument('--out',type=Path)
 ap.add_argument('-s',choices=['TB321FU'])
 mode=ap.add_mutually_exclusive_group()
 mode.add_argument('--query-type',action='store_true',help='one QueryType only on the verified USB path')
 mode.add_argument('--query-series',action='store_true',help='three QueryType requests on one verified connection')
 args=ap.parse_args()
 if (args.query_type or args.query_series) and (not args.s or not args.out):
  ap.error('QueryType requires -s TB321FU and an observation file')
 if args.out and args.out.with_suffix('.extra.json').exists():
  ap.error('Choose a fresh host record')
 route=None
 info=json.loads(args.image.with_suffix('.json').read_text())
 if not info['sample'] or not 85<=info['capture_sec']<=180 or not {'tb-usb=5','tb321fu-desktop=2'} & set(info['args'].split()):
  sys.exit('Expected a timed USB device-mode image')
 subprocess.run([sys.executable,Path(__file__).with_name('pack-tb321fu-stage5.py'),
                 '--check',args.image,'--mode','capture'],check=True)
 d=own()
 if not d or d.get('idVendor')!=0x17ef:sys.exit('Start with TB321FU connected in Android')
 port=d['locationID']
 if args.query_type or args.query_series:
  from tb321fu_usb_type import Route
  route=Route(d,args.s)
 started=time.monotonic()
 end=started+info['capture_sec']+75
 details_at=0
 details_done=False
 prior=brief(d)
 stream=args.out.open('x') if args.out else sys.stdout
 def emit(data):
  line=json.dumps(data,ensure_ascii=False)
  print(line,file=stream,flush=True)
  if stream!=sys.stdout:print(line,flush=True)
 emit(dict(sample=info['sample'],image=info['sha256'],started=int(time.time()),port=hex(port),record=prior))
 moved=False
 while time.monotonic()<end:
  time.sleep(.45)
  entries=[n for n in records() if n['locationID']==port]
  if len(entries)>1:sys.exit('Ambiguous USB port state')
  if route:route.seen(entries[0] if entries else None)
  now=brief(entries[0]) if entries else None
  elapsed=round(time.monotonic()-started,2)
  if now!=prior:
   # Avoid storing any iPadOS or neighbouring device identifiers.
   emit(dict(elapsed=elapsed,record=now))
   moved=True;prior=now
  if (args.out and now and now.get('idVendor')==0x05ac and now.get('idProduct')
          and not details_done and elapsed>=details_at):
   details_at=elapsed+2
   try:
    details=apple_details(port,now['idProduct'])
   except (ValueError,OSError,subprocess.SubprocessError,struct.error):
    details={}
   if details.get('host_ios') and details.get('usbmuxd_speed') and details.get('interface'):
    if route:
     if args.query_series:details['query_series']=[]
     try:details['query_type']=route.ask(records,series=details.get('query_series'))
     except (ValueError,TypeError,OSError,plistlib.InvalidFileException,subprocess.SubprocessError,struct.error):
      details['query_type']='invalid'
    proof=dict(sample=info['sample'],image=info['sha256'],port=hex(port),
               observed=int(time.time()),product=now['idProduct'],details=details)
    with args.out.with_suffix('.extra.json').open('x') as extra:
     json.dump(proof,extra,indent=2)
     extra.write('\n')
    details_done=True
    print(json.dumps(details),flush=True)
  if moved and elapsed>info['capture_sec']+10 and now and now['idVendor']==0x17ef:
   if entries[0].get('USB Serial Number')=='TB321FU':break
 if args.out:stream.close()
if __name__=='__main__':main()
