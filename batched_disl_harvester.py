#!/usr/bin/env python3
"""
Batched DISL Contract Harvester
===============================
Downloads contracts from the deduplicated DISL dataset in batches of 1000,
processes them, then moves to the next batch while cleaning up previous ones.

This solves the massive duplication problem by using the clean DISL dataset
and managing contracts in manageable batches.

Usage:
    python batched_disl_harvester.py --batch-size 1000 --output batches/
"""

import json
import argparse
import shutil
from pathlib import Path
from typing import List, Dict, Any, Optional
from dataclasses import dataclass
import time
from datasets import load_dataset


@dataclass
class BatchInfo:
    """Information about a contract batch."""
    batch_id: int
    start_index: int
    end_index: int
    contracts_downloaded: int
    contracts_processed: int
    success_rate: float
    timestamp: str
    status: str  # 'downloading', 'ready', 'processing', 'completed', 'archived'


class BatchedDislHarvester:
    """Manages batched downloading and processing of DISL contracts."""
    
    def __init__(self, output_dir: Path, batch_size: int = 1000):
        self.output_dir = Path(output_dir)
        self.batch_size = batch_size
        self.batches_dir = self.output_dir / "batches"
        self.archive_dir = self.output_dir / "archive"
        self.state_file = self.output_dir / "batch_state.json"
        
        # Create directories
        self.batches_dir.mkdir(parents=True, exist_ok=True)
        self.archive_dir.mkdir(parents=True, exist_ok=True)
        
        # Load or initialize state
        self.state = self._load_state()
        
    def _load_state(self) -> Dict[str, Any]:
        """Load batch processing state."""
        if self.state_file.exists():
            with open(self.state_file, 'r') as f:
                return json.load(f)
        return {
            'current_batch': 1,
            'next_start_index': 0,
            'batches': {},
            'total_processed': 0
        }
    
    def _save_state(self):
        """Save batch processing state."""
        with open(self.state_file, 'w') as f:
            json.dump(self.state, f, indent=2)
    
    def _get_batch_dir(self, batch_id: int) -> Path:
        """Get directory for a specific batch."""
        return self.batches_dir / f"batch_{batch_id:03d}"
    
    def download_next_batch(self) -> Optional[BatchInfo]:
        """Download the next batch of contracts from deduplicated DISL."""
        batch_id = self.state['current_batch']
        start_index = self.state['next_start_index']
        end_index = start_index + self.batch_size
        
        print(f"📥 DOWNLOADING BATCH {batch_id}")
        print(f"   Contracts {start_index:,} to {end_index:,}")
        print()
        
        batch_dir = self._get_batch_dir(batch_id)
        batch_dir.mkdir(exist_ok=True)
        
        batch_info = BatchInfo(
            batch_id=batch_id,
            start_index=start_index,
            end_index=end_index,
            contracts_downloaded=0,
            contracts_processed=0,
            success_rate=0.0,
            timestamp=time.strftime("%Y-%m-%d %H:%M:%S"),
            status='downloading'
        )
        
        try:
            # Load the deduplicated DISL dataset
            print("🔗 Loading deduplicated DISL dataset...")
            dataset = load_dataset("ASSERT-KTH/DISL", "decomposed", split="train")
            
            # Get the slice we want
            batch_data = dataset.select(range(start_index, min(end_index, len(dataset))))
            
            # Convert to our format and save
            contracts = []
            corpus_file = batch_dir / "corpus.jsonl"
            
            with open(corpus_file, 'w') as f:
                for i, item in enumerate(batch_data):
                    # Convert DISL format to our expected format
                    # Use the actual contract_name from DISL dataset, not generic names
                    contract_name = item.get('contract_name', f'Contract_{start_index + i}')
                    
                    contract = {
                        'contract_name': contract_name,
                        'source_code': item.get('source_code', ''),
                        'solidity_version': item.get('solidity_version', ''),
                        'type': self._classify_contract_type(item.get('source_code', '')),
                        'deployability': self._assess_deployability(item.get('source_code', '')),
                        'batch_id': batch_id,
                        'index_in_batch': i,
                        'global_index': start_index + i,
                        # Preserve additional DISL metadata
                        'address': item.get('address', ''),
                        'bytecode': item.get('bytecode', ''),
                        'optimization_used': item.get('optimization_used', False),
                        'runs': item.get('runs', 0),
                        'evm_version': item.get('evm_version', ''),
                        'license_type': item.get('license_type', ''),
                        'proxy': item.get('proxy', False)
                    }
                    
                    contracts.append(contract)
                    f.write(json.dumps(contract) + '\n')
            
            batch_info.contracts_downloaded = len(contracts)
            batch_info.status = 'ready'
            
            # Save batch info
            batch_info_file = batch_dir / "batch_info.json"
            with open(batch_info_file, 'w') as f:
                json.dump({
                    'batch_id': batch_info.batch_id,
                    'start_index': batch_info.start_index,
                    'end_index': batch_info.end_index,
                    'contracts_downloaded': batch_info.contracts_downloaded,
                    'timestamp': batch_info.timestamp,
                    'status': batch_info.status
                }, f, indent=2)
            
            # Update state
            self.state['batches'][str(batch_id)] = {
                'start_index': start_index,
                'end_index': end_index,
                'contracts_downloaded': batch_info.contracts_downloaded,
                'status': 'ready'
            }
            self.state['current_batch'] = batch_id + 1
            self.state['next_start_index'] = end_index
            self._save_state()
            
            print(f"✅ Downloaded {batch_info.contracts_downloaded} contracts to {batch_dir}")
            print()
            
            return batch_info
            
        except Exception as e:
            print(f"❌ Error downloading batch {batch_id}: {e}")
            batch_info.status = 'error'
            return None
    
    def _classify_contract_type(self, source_code: str) -> str:
        """Simple contract type classification."""
        source_lower = source_code.lower()
        
        if 'erc721' in source_lower or 'nft' in source_lower:
            return 'erc721'
        elif 'erc20' in source_lower or 'token' in source_lower:
            return 'erc20'
        elif 'game' in source_lower or 'lottery' in source_lower:
            return 'game'
        elif 'governance' in source_lower or 'voting' in source_lower:
            return 'governance'
        elif 'defi' in source_lower or 'swap' in source_lower or 'pool' in source_lower:
            return 'defi'
        else:
            return 'other'
    
    def _assess_deployability(self, source_code: str) -> str:
        """Assess how deployable a contract is."""
        # Look for constructor arguments
        if 'constructor(' in source_code:
            # Check for address parameters (usually need external contracts)
            if 'address' in source_code.split('constructor(')[1].split(')')[0]:
                return 'needs_addresses'
            else:
                return 'simple'
        else:
            return 'trivial'
    
    def get_ready_batch(self) -> Optional[Path]:
        """Get the path to a batch that's ready for processing."""
        for batch_id_str, batch_data in self.state['batches'].items():
            if batch_data['status'] == 'ready':
                batch_dir = self._get_batch_dir(int(batch_id_str))
                if batch_dir.exists() and (batch_dir / "corpus.jsonl").exists():
                    return batch_dir
        return None
    
    def mark_batch_processing(self, batch_dir: Path):
        """Mark a batch as currently being processed."""
        batch_info_file = batch_dir / "batch_info.json"
        if batch_info_file.exists():
            with open(batch_info_file, 'r') as f:
                info = json.load(f)
            batch_id = info['batch_id']
            
            # Update status
            info['status'] = 'processing'
            self.state['batches'][str(batch_id)]['status'] = 'processing'
            
            with open(batch_info_file, 'w') as f:
                json.dump(info, f, indent=2)
            self._save_state()
    
    def mark_batch_completed(self, batch_dir: Path, success_rate: float):
        """Mark a batch as completed with results."""
        batch_info_file = batch_dir / "batch_info.json"
        if batch_info_file.exists():
            with open(batch_info_file, 'r') as f:
                info = json.load(f)
            batch_id = info['batch_id']
            
            # Update status
            info['status'] = 'completed'
            info['success_rate'] = success_rate
            info['completed_timestamp'] = time.strftime("%Y-%m-%d %H:%M:%S")
            
            self.state['batches'][str(batch_id)]['status'] = 'completed'
            self.state['batches'][str(batch_id)]['success_rate'] = success_rate
            self.state['total_processed'] += info.get('contracts_downloaded', 0)
            
            with open(batch_info_file, 'w') as f:
                json.dump(info, f, indent=2)
            self._save_state()
    
    def archive_old_batches(self, keep_recent: int = 2):
        """Archive old completed batches to save disk space."""
        completed_batches = []
        
        for batch_id_str, batch_data in self.state['batches'].items():
            if batch_data['status'] == 'completed':
                completed_batches.append((int(batch_id_str), batch_data))
        
        # Sort by batch ID and keep only the most recent ones
        completed_batches.sort(key=lambda x: x[0])
        
        if len(completed_batches) > keep_recent:
            batches_to_archive = completed_batches[:-keep_recent]
            
            for batch_id, batch_data in batches_to_archive:
                batch_dir = self._get_batch_dir(batch_id)
                archive_path = self.archive_dir / f"batch_{batch_id:03d}.tar.gz"
                
                if batch_dir.exists():
                    print(f"📦 Archiving batch {batch_id} to {archive_path}")
                    
                    # Create tar.gz archive
                    import tarfile
                    with tarfile.open(archive_path, 'w:gz') as tar:
                        tar.add(batch_dir, arcname=f"batch_{batch_id:03d}")
                    
                    # Remove original directory
                    shutil.rmtree(batch_dir)
                    
                    # Update state
                    self.state['batches'][str(batch_id)]['status'] = 'archived'
                    self.state['batches'][str(batch_id)]['archive_path'] = str(archive_path)
            
            self._save_state()
            print(f"✅ Archived {len(batches_to_archive)} old batches")
    
    def get_status(self) -> Dict[str, Any]:
        """Get current status of all batches."""
        status = {
            'current_batch': self.state['current_batch'],
            'next_start_index': self.state['next_start_index'],
            'total_processed': self.state['total_processed'],
            'batches': {}
        }
        
        for batch_id_str, batch_data in self.state['batches'].items():
            batch_id = int(batch_id_str)
            batch_dir = self._get_batch_dir(batch_id)
            
            status['batches'][batch_id_str] = {
                'status': batch_data['status'],
                'contracts': batch_data.get('contracts_downloaded', 0),
                'success_rate': batch_data.get('success_rate', 0.0),
                'exists': batch_dir.exists() if batch_data['status'] != 'archived' else False
            }
        
        return status


def main():
    parser = argparse.ArgumentParser(description="Batched DISL Contract Harvester")
    parser.add_argument("--output", type=str, default="disl_batches", 
                       help="Output directory for batches")
    parser.add_argument("--batch-size", type=int, default=1000,
                       help="Number of contracts per batch")
    parser.add_argument("--download", action="store_true",
                       help="Download next batch")
    parser.add_argument("--status", action="store_true",
                       help="Show current status")
    parser.add_argument("--archive", action="store_true",
                       help="Archive old completed batches")
    
    args = parser.parse_args()
    
    harvester = BatchedDislHarvester(args.output, args.batch_size)
    
    if args.status:
        status = harvester.get_status()
        print("📊 BATCH STATUS")
        print(f"Current batch: {status['current_batch']}")
        print(f"Next start index: {status['next_start_index']:,}")
        print(f"Total processed: {status['total_processed']:,}")
        print()
        
        for batch_id, info in status['batches'].items():
            print(f"Batch {batch_id}: {info['status']} ({info['contracts']} contracts, {info['success_rate']:.1%} success)")
    
    elif args.download:
        batch_info = harvester.download_next_batch()
        if batch_info:
            print(f"✅ Batch {batch_info.batch_id} ready for processing")
    
    elif args.archive:
        harvester.archive_old_batches()
    
    else:
        print("Use --download, --status, or --archive")


if __name__ == "__main__":
    main()
